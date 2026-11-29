"""Himalayas remote job board: the official public API (https://himalayas.app/docs/remote-jobs-api).
Terms: credit Himalayas as the source and send people to `applicationLink`; no passing jobs on to other boards."""

import json
from datetime import datetime, timezone
from urllib.parse import urlencode

from jobbot.http import SourceRefused
from jobbot.sources.habr import html_to_text
from jobbot.vacancy import Vacancy

SEARCH_URL = "https://himalayas.app/jobs/api/search"
GUID_PREFIX = "https://himalayas.app/companies/"


class HimalayasSource:
    """Every run: one page (20 newest jobs) per query, only jobs open to applicants from `country`
    (no country limit, or the country in the list). The description comes with the search answer."""

    name = "himalayas"

    def __init__(self, queries: list[str], http, country: str = "BY"):
        self.queries = queries
        self.http = http
        self.country = country

    def fetch(self) -> list[Vacancy]:
        found: dict[str, Vacancy] = {}
        for q in self.queries:
            url = f"{SEARCH_URL}?{urlencode({'q': q, 'country': self.country, 'sort': 'recent'})}"
            try:
                jobs = parse_himalayas_jobs(self.http.get(url).text)
            except ValueError as e:  # an error page instead of JSON
                raise SourceRefused(f"not JSON on {url}") from e
            for v in jobs:
                found.setdefault(v.key, v)
        return list(found.values())


def parse_himalayas_jobs(body: str) -> list[Vacancy]:
    return [_vacancy(job) for job in json.loads(body).get("jobs") or []]


def _vacancy(job: dict) -> Vacancy:
    countries = job.get("locationRestrictions") or []
    if not countries:
        location, note = "удалённо, весь мир", "без ограничений по стране"
    else:
        location = "удалённо: " + ", ".join(countries)
        note = ("открыто для Беларуси " if "Belarus" in countries else "") + f"(страны: {', '.join(countries)})"
    guid = job["guid"]
    return Vacancy(
        source="himalayas",
        source_id=guid.removeprefix(GUID_PREFIX),
        url=job.get("applicationLink") or guid,
        title=job["title"],
        company=job.get("companyName"),
        location=location,
        remote=True,
        text=f"Himalayas: удалённо, {note}\n\n{html_to_text(job.get('description') or job.get('excerpt') or '')}",
        posted_at=datetime.fromtimestamp(job["pubDate"], timezone.utc) if job.get("pubDate") else None,
    )
