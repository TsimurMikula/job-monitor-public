"""Exact vacancy text for an application. WebFetch would give a model's retelling, so pages are parsed
with the bot's own parsers: Habr (JobPosting data) and public Telegram posts. Anything else
(LinkedIn, company sites) the owner pastes by hand."""

import json
import re
from datetime import date

from jobbot.dedup import dedup_keys
from jobbot.sources.habr import LIST_URL, _LD_JSON, html_to_text
from jobbot.sources.telegram import parse_channel_page
from jobbot.vacancy import Vacancy

HABR = re.compile(r"career\.habr\.com/vacancies/(\d+)")
TELEGRAM = re.compile(r"t(?:elegram)?\.me/(?:s/)?(\w+)/(\d+)")
TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "h", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"]))


class Unsupported(Exception):
    """No parser for this site: the owner pastes the text."""


def fetch_vacancy(url: str, http) -> Vacancy:
    if m := HABR.search(url):
        return _habr(m[1], http)
    if m := TELEGRAM.search(url):
        return _telegram(m[1], int(m[2]), http)
    raise Unsupported(f"нет парсера для {url}: вставь текст вакансии")


def _habr(vacancy_id: str, http) -> Vacancy:
    url = f"https://career.habr.com/vacancies/{vacancy_id}"
    html = http.get(url, referer=LIST_URL).text
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            company = (data.get("hiringOrganization") or {}).get("name")
            return Vacancy("habr", vacancy_id, url, data.get("title") or "", company, None, None,
                           html_to_text(data.get("description", "")), None)
    raise Unsupported(f"{url}: на странице нет описания вакансии, вставь текст")


def _telegram(handle: str, post_id: int, http) -> Vacancy:
    html = http.get(f"https://t.me/s/{handle}?before={post_id + 1}").text
    for v in parse_channel_page(html, handle):
        if v.source_id == f"{handle}/{post_id}":
            return v
    raise Unsupported(f"пост t.me/{handle}/{post_id} не найден: вставь текст")


def tracker_keys(v: Vacancy) -> list[str]:
    """Keys to recognise the vacancy when it shows up again: links and company+title, not the text hash."""
    return [k for k in dedup_keys(v) if k.startswith(("url:", "ct:"))]


def application_id(company: str | None, title: str, today: date) -> str:
    return "-".join(part for part in [today.isoformat(), _slug(company or "")[:20], _slug(title)[:30]] if part)


def _slug(text: str) -> str:
    latin = "".join(TRANSLIT.get(c, c) for c in text.lower())
    return re.sub(r"[^a-z0-9]+", "-", latin).strip("-")
