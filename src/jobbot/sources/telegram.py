"""Public Telegram channels: parse the web preview page t.me/s/<channel>."""

import random
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from itertools import dropwhile, takewhile

from jobbot.http import SourceRefused
from jobbot.state import ChannelState, State
from jobbot.vacancy import Vacancy

# How often to visit a channel, by registry tier (docs/fetch-policy.md). A bit under the nominal
# 12 h / 24 h / 48 h so that runs drifting by an hour or two do not skip a day.
VISIT_EVERY = {"high": timedelta(hours=6), "normal": timedelta(hours=20), "rare": timedelta(hours=44)}

RESUME_TAG = re.compile(r"#резюме|\A\W*резюме\b", re.IGNORECASE)  # tag, or "🔥 Резюме ..." first word
HASHTAGS_ONLY = re.compile(r"\W*#\S+(?:[\s,]+[#$]\S+)*\W*")
ROLE = re.compile(r"develop|разработ|engineer|инженер|программист|architect|архитект|lead|лид"
                  r"|кодер|\b(?:vibe)?coder|programmer|product\s+builder|автоматизатор", re.IGNORECASE)
# AI-track roles in words that companies and headings use too: only for the second line of a card.
CARD_ROLE = re.compile(r"автоматизаци|интегратор|builder|в(?:а|е)?йб[- ]?код|vibe[- ]?cod|claude\s+code",
                       re.IGNORECASE)


PAGE_URL = "https://t.me/s/{handle}"


class TelegramSource:
    """Reads the web preview of a few due channels per run (docs/fetch-policy.md)."""

    name = "telegram"

    def __init__(self, registry: list[dict], state: State, http, limit: int, now, rng=random):
        self.registry = registry
        self.state = state
        self.http = http
        self.limit = limit
        self.now = now
        self.rng = rng

    def fetch(self) -> list[Vacancy]:
        now = self.now()
        found = []
        for handle in pick_channels(self.registry, self.state.channels, now, self.limit, self.rng):
            found += self._read_channel(handle, now)
        return found

    def _read_channel(self, handle: str, now: datetime) -> list[Vacancy]:
        ch = self.state.channels.setdefault(handle, ChannelState())
        html = self.http.get(PAGE_URL.format(handle=handle)).text
        vacancies, newest = _read_page(html, handle)
        if newest is None and ch.last_post_id is not None:
            raise SourceRefused(f"no posts on t.me/s/{handle}, there were before")
        if ch.last_post_id is None:  # first visit: old posts are not news
            for v in vacancies:
                self.state.mark_seen(v.key, now)
        else:
            ch.posts += sum(1 for v in vacancies if _post_id(v) > ch.last_post_id)
        ch.last_visit = now
        if newest is not None:
            ch.last_post_id = max(newest, ch.last_post_id or 0)
        return vacancies


def pick_channels(registry: list[dict], states: dict[str, ChannelState], now: datetime,
                  limit: int, rng=random) -> list[str]:
    """Active channels whose visit is due, most overdue first, at most `limit`, in random order."""
    due = []
    for ch in registry:
        if ch.get("status") != "active":
            continue
        every = VISIT_EVERY[ch.get("tier", "normal")]
        last = states.get(ch["handle"], ChannelState()).last_visit
        overdue = float("inf") if last is None else (now - last) / every
        if overdue >= 1:
            due.append((overdue, rng.random(), ch["handle"]))
    picked = [handle for *_, handle in sorted(due, reverse=True)[:limit]]
    rng.shuffle(picked)
    return picked


def parse_channel_page(html: str, handle: str) -> list[Vacancy]:
    return _read_page(html, handle)[0]


def _read_page(html: str, handle: str) -> tuple[list[Vacancy], int | None]:
    """Vacancy posts (no resumes, no empty posts) and the newest post id on the page."""
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    vacancies = []
    for post in parser.posts:
        text = _clean(post["text"])
        if not text or RESUME_TAG.search(text):
            continue
        vacancies.append(_vacancy(handle, post, text))
    newest = max((p["id"] for p in parser.posts), default=None)
    return vacancies, newest


def _post_id(v: Vacancy) -> int:
    return int(v.source_id.rsplit("/", 1)[1])


def _vacancy(handle: str, post: dict, text: str) -> Vacancy:
    post_id = post["id"]
    title, company = _title_and_company(text)
    return Vacancy(
        source="telegram",
        source_id=f"{handle}/{post_id}",
        url=f"https://t.me/{handle}/{post_id}",
        title=title,
        company=company,
        location=None,
        remote=None,
        text=text,
        posted_at=datetime.fromisoformat(post["time"]) if post["time"] else None,
        links=post["links"],
    )


def _title_and_company(text: str) -> tuple[str, str | None]:
    """Post title is its first meaningful line; posts often start with a hashtag line,
    and some channels put the company on the line right above the role."""
    stripped = [_strip_decor(line) for line in text.splitlines() if not HASHTAGS_ONLY.fullmatch(line)]
    lines = [line for line in stripped if line]
    if not lines:
        return text[:120], None
    if len(lines) > 1 and not ROLE.search(lines[0]):
        card = _is_card(stripped)
        role = ROLE.search(lines[1]) or card and CARD_ROLE.search(lines[1])
        if role and (card or len(lines[0]) <= 40):
            return lines[1][:120], lines[0]
    return lines[0][:120], None


def _is_card(stripped: list[str]) -> bool:
    """An hh-style card: company, role, maybe salary, "Опыт работы: ..." with no blank lines in between.
    There the first line is a company however long; elsewhere a long one is an opening phrase."""
    head = list(takewhile(bool, dropwhile(lambda line: not line, stripped)))
    return any(line.startswith("Опыт работы:") for line in head[2:4])


def _strip_decor(line: str) -> str:
    """Drop leading/trailing emoji and punctuation."""
    return re.sub(r"^\W+|\s+$", "", line)


def _clean(text: str) -> str:
    text = text.replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class _PageParser(HTMLParser):
    """Collects posts: id, text (with line breaks), links, publication time."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts: list[dict] = []
        self._text_depth = 0  # >0 while inside the post text div

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "div" and "tgme_widget_message" in classes and a.get("data-post"):
            post_id = int(a["data-post"].rsplit("/", 1)[1])
            self.posts.append({"id": post_id, "text": "", "links": [], "time": None})
            return
        if not self.posts:
            return
        post = self.posts[-1]
        if self._text_depth:
            if tag == "div":
                self._text_depth += 1
            elif tag == "br":
                post["text"] += "\n"
            elif tag == "a" and (a.get("href") or "").startswith("http"):
                post["links"].append(a["href"])
        elif tag == "div" and "js-message_text" in classes:
            self._text_depth = 1
        elif tag == "time" and a.get("datetime"):
            post["time"] = a["datetime"]

    def handle_endtag(self, tag):
        if self._text_depth and tag == "div":
            self._text_depth -= 1

    def handle_data(self, data):
        if self._text_depth and self.posts:
            self.posts[-1]["text"] += data
