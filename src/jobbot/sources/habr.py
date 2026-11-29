"""Habr Career: parse the public vacancies RSS feed and, for a few vacancies, their pages."""

import json
import random
import re
from html.parser import HTMLParser
import xml.etree.ElementTree as ET
from dataclasses import replace
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from jobbot.http import PoliteSession, SourceRefused
from jobbot.vacancy import Vacancy

RSS_URL = "https://career.habr.com/vacancies/rss"
LIST_URL = "https://career.habr.com/vacancies"  # Referer: a person opens a vacancy from the list
MAX_DETAILS = 3  # vacancy pages per run (docs/fetch-policy.md)


class HabrSource:
    name = "habr"

    def __init__(self, queries: list[str], http: PoliteSession, rng=random, max_details: int = MAX_DETAILS):
        self.queries = queries
        self.http = http
        self.rng = rng
        self.details_left = max_details

    def details(self, v: Vacancy) -> Vacancy:
        """Add the full description from the vacancy page (RSS gives a short one).
        At most `max_details` pages per run; after a refusal no more pages this run."""
        if self.details_left <= 0:
            return v
        self.details_left -= 1
        try:
            response = self.http.get(v.url, referer=LIST_URL)
            full = parse_habr_vacancy(response.text)
            if not full:
                raise SourceRefused(f"no description on {v.url}")
        except SourceRefused:
            self.details_left = 0
            raise
        return replace(v, text=f"{v.text}\n\n{full}")

    def fetch(self) -> list[Vacancy]:
        queries = self.queries[:]
        self.rng.shuffle(queries)
        found: dict[str, Vacancy] = {}
        for q in queries:
            response = self.http.get(f"{RSS_URL}?{urlencode({'q': q, 'type': 'all'})}")
            for v in parse_habr_rss(response.text):
                found.setdefault(v.key, v)
        return list(found.values())

# Title looks like: Требуется «Angular-разработчик» (Санкт-Петербург)
_TITLE = re.compile(r"«(?P<title>.*)»(?:\s*\((?P<location>[^()]*)\))?\s*$")


def parse_habr_rss(xml: str) -> list[Vacancy]:
    root = ET.fromstring(xml)
    return [_parse_item(item) for item in root.iter("item")]


def _parse_item(item: ET.Element) -> Vacancy:
    raw_title = item.findtext("title", "")
    description = item.findtext("description", "")
    match = _TITLE.search(raw_title)
    title = match["title"] if match else raw_title
    location = match["location"] if match else None
    _, _, skills_text = description.partition("Требуемые навыки:")
    skills = [s.strip().removeprefix("#").removesuffix(".") for s in skills_text.split(",") if s.strip()]
    pub_date = item.findtext("pubDate")
    return Vacancy(
        source="habr",
        source_id=item.findtext("guid", "").strip(),
        url=item.findtext("link", "").strip(),
        title=title,
        company=item.findtext("author"),
        location=location,
        remote="Можно удалённо" in description,
        text=description,
        posted_at=parsedate_to_datetime(pub_date) if pub_date else None,
        skills=skills,
    )


_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def parse_habr_vacancy(html: str) -> str:
    """Full description from the vacancy page's JobPosting data; empty if the page has none."""
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return html_to_text(data.get("description", ""))
    return ""


class _TextParser(HTMLParser):
    BLOCKS = {"p", "li", "br", "div", "h1", "h2", "h3", "h4", "ul", "ol", "tr"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)
