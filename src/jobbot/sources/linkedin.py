"""LinkedIn guest job search (no account): a minimal client after JobSpy, see docs/fetch-policy.md."""

import random
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlencode

from jobbot.http import SourceRefused
from jobbot.sources.habr import _TextParser
from jobbot.vacancy import Vacancy

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
PUBLIC_SEARCH_URL = "https://www.linkedin.com/jobs/search"  # Referer: a person opens a job from the search page
VIEW_URL = "https://www.linkedin.com/jobs/view/{}"
LOGIN_WALL = ("/authwall", "/login", "/signup", "/checkpoint", "/uas/")


class LinkedInSource:
    """A short visit every run: one search page (searches taken in turn), then up to 3 job pages
    until the first refusal. Runners get 429 after a request or two, so a visit never asks for more."""

    name = "linkedin"

    def __init__(self, searches: list[dict], state, http, rng=random, max_details: int = 3,
                 gap_hours: tuple[float, float] = (2, 2.5), posted_within_hours: int = 7 * 24):
        self.searches = searches  # {keywords, location, remote}
        self.source_state = state.source(self.name)  # .cursor: the search for the next visit
        self.http = http
        self.rng = rng
        self.details_left = max_details
        self.gap_hours = gap_hours
        self.posted_within_hours = posted_within_hours
        self.search = searches[self.source_state.cursor % len(searches)]

    def visit_gap(self) -> timedelta:
        """Runs are 3+ hours apart: this only keeps manual reruns from piling up visits."""
        return timedelta(hours=self.rng.uniform(*self.gap_hours))

    def fetch(self) -> list[Vacancy]:
        self.search = self.searches[self.source_state.cursor % len(self.searches)]
        self.source_state.cursor = (self.source_state.cursor + 1) % len(self.searches)
        query = {"keywords": self.search["keywords"], "location": self.search["location"],
                 **self._remote(), "f_TPR": f"r{self.posted_within_hours * 3600}", "sortBy": "DD", "start": 0}
        cards = parse_linkedin_cards(_page(self.http, f"{SEARCH_URL}?{urlencode(query)}"))
        remote = True if self.search.get("remote") else None
        note = f"LinkedIn: найдено по запросу «{self.search['keywords']}», {self.search['location']}" + (
            ", удалённо" if remote else "")
        return [replace(v, remote=remote, text=note) for v in cards]

    def details(self, v: Vacancy) -> Vacancy:
        """Add the job description (cards have none). At most `max_details` pages per visit;
        after a refusal or an empty page no more pages this visit."""
        if self.details_left <= 0:
            return v
        self.details_left -= 1
        public = {"keywords": self.search["keywords"], "location": self.search["location"], **self._remote()}
        try:
            full = parse_linkedin_description(_page(self.http, v.url, referer=f"{PUBLIC_SEARCH_URL}?{urlencode(public)}"))
            if not full:
                raise SourceRefused(f"no description on {v.url}")
        except SourceRefused:
            self.details_left = 0
            raise
        return replace(v, text=f"{v.text}\n\n{full}")

    def _remote(self) -> dict:
        return {"f_WT": "2"} if self.search.get("remote") else {}


def _page(http, url: str, referer: str | None = None) -> str:
    """Page text; a redirect to the login wall is a refusal (we never sign in)."""
    response = http.get(url, referer=referer)
    if any(part in response.url for part in LOGIN_WALL):
        raise SourceRefused(f"login wall on {url}")
    return response.text
_JOB_ID = re.compile(r"(?:urn:li:jobPosting:|-)(\d+)(?:[?#]|$)")


class _CardsParser(HTMLParser):
    """Search cards: div.base-search-card with title (h3), company (h4), location (span), date (time)."""

    FIELDS = {"base-search-card__title": "title", "base-search-card__subtitle": "company",
              "job-search-card__location": "location"}

    def __init__(self):
        super().__init__()
        self.cards: list[dict] = []
        self.field: tuple[str, str] | None = None  # (field name, closing tag)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "div" and "base-search-card" in classes:
            self.cards.append({"urn": a.get("data-entity-urn") or ""})
        if not self.cards:
            return
        card = self.cards[-1]
        if tag == "a" and "base-card__full-link" in classes:
            card["href"] = a.get("href") or ""
        if tag == "time" and a.get("datetime"):
            card["date"] = a["datetime"]
        for cls, name in self.FIELDS.items():
            if cls in classes:
                self.field = (name, tag)
                card[name] = ""

    def handle_endtag(self, tag):
        if self.field and tag == self.field[1]:
            self.field = None

    def handle_data(self, data):
        if self.field:
            self.cards[-1][self.field[0]] += data


def _job_id(card: dict) -> str | None:
    for value in (card["urn"], card.get("href", "").split("?")[0]):
        if match := _JOB_ID.search(value):
            return match[1]
    return None


def _clean(text: str | None) -> str | None:
    return " ".join(text.split()) or None if text else None


class _DescriptionParser(_TextParser):
    """Text of div.show-more-less-html__markup (nested divs included), blocks on separate lines."""

    MARKER = "show-more-less-html__markup"

    def __init__(self):
        super().__init__()
        self.depth = 0  # open divs inside the description; 0 = outside

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.depth += tag == "div"
            super().handle_starttag(tag, attrs)
        elif tag == "div" and self.MARKER in (dict(attrs).get("class") or ""):
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= tag == "div"
            super().handle_endtag(tag)

    def handle_data(self, data):
        if self.depth:
            super().handle_data(data)


def parse_linkedin_description(html: str) -> str:
    parser = _DescriptionParser()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def parse_linkedin_cards(html: str) -> list[Vacancy]:
    parser = _CardsParser()
    parser.feed(html)
    parser.close()
    vacancies = []
    for card in parser.cards:
        job_id, title = _job_id(card), _clean(card.get("title"))
        if not job_id or not title:
            continue
        date = card.get("date")
        vacancies.append(Vacancy(
            source="linkedin", source_id=job_id, url=VIEW_URL.format(job_id), title=title,
            company=_clean(card.get("company")), location=_clean(card.get("location")), remote=None,
            text="", posted_at=datetime.fromisoformat(date).replace(tzinfo=timezone.utc) if date else None,
        ))
    return vacancies
