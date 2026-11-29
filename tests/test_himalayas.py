import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from jobbot.http import SourceRefused
from jobbot.sources.himalayas import HimalayasSource, parse_himalayas_jobs

RAW_SEARCH = Path(__file__).parent / "fixtures" / "raw" / "himalayas" / "search_angular_by.json"  # runner, 24.10


def test_parses_jobs_from_saved_search():
    jobs = parse_himalayas_jobs(RAW_SEARCH.read_text(encoding="utf-8"))
    assert len(jobs) == 20
    worldwide = jobs[2]
    assert worldwide.key == "himalayas:yellow-card/jobs/senior-frontend-engineer-3135982811"
    assert worldwide.url == "https://himalayas.app/companies/yellow-card/jobs/senior-frontend-engineer-3135982811?utm_source=api"
    assert worldwide.title == "Senior Frontend Engineer"
    assert worldwide.company == "Yellow Card"
    assert worldwide.remote is True
    assert worldwide.location == "удалённо, весь мир"
    assert worldwide.posted_at == datetime(2026, 10, 24, 7, 2, 36, tzinfo=timezone.utc)
    first_line, *rest = worldwide.text.splitlines()
    assert first_line == "Himalayas: удалённо, без ограничений по стране"
    assert "Who We Are" in rest  # the description as plain text, HTML tags gone
    assert "<h3>" not in worldwide.text
    belarus = jobs[10]
    assert belarus.title == "Senior/Expert Java Developer - Remote"
    assert belarus.location == "удалённо: Belarus"
    assert belarus.text.splitlines()[0] == "Himalayas: удалённо, открыто для Беларуси (страны: Belarus)"


def test_response_without_jobs_gives_nothing():
    assert parse_himalayas_jobs('{"jobs": [], "totalCount": 0}') == []


def _job(slug: str, title: str = "Angular Developer") -> dict:
    return {"guid": f"https://himalayas.app/companies/acme/jobs/{slug}", "title": title, "companyName": "Acme",
            "locationRestrictions": [], "description": "<p>Angular</p>", "pubDate": 1792825356}


class FakeHttp:
    """Search answers by the `q` parameter; a query missing from `bodies` gets the saved runner response."""

    def __init__(self, bodies=None):
        self.bodies = bodies or {}
        self.calls = []

    def get(self, url, referer=None):
        self.calls.append(url)
        q = parse_qs(urlparse(url).query)["q"][0]
        text = self.bodies.get(q, RAW_SEARCH.read_text(encoding="utf-8"))
        return type("Response", (), {"text": text, "url": url})


def test_a_visit_searches_every_query_among_jobs_open_to_belarus():
    http = FakeHttp({
        "Angular": json.dumps({"jobs": [_job("a"), _job("both")]}),
        "NestJS": json.dumps({"jobs": [_job("both"), _job("n", "NestJS Developer")]}),
    })
    jobs = HimalayasSource(["Angular", "NestJS"], http).fetch()
    queries = [parse_qs(urlparse(url).query) for url in http.calls]
    assert [q["q"] for q in queries] == [["Angular"], ["NestJS"]]
    assert all(q["country"] == ["BY"] and q["sort"] == ["recent"] for q in queries)
    assert all(url.startswith("https://himalayas.app/jobs/api/search?") for url in http.calls)
    assert [v.key for v in jobs] == ["himalayas:acme/jobs/a", "himalayas:acme/jobs/both", "himalayas:acme/jobs/n"]


def test_a_search_with_no_jobs_is_not_a_refusal():
    assert HimalayasSource(["Angular"], FakeHttp({"Angular": '{"jobs": []}'})).fetch() == []


def test_an_answer_that_is_not_json_is_a_refusal():
    http = FakeHttp({"Angular": "<html>Too many requests</html>"})
    with pytest.raises(SourceRefused):
        HimalayasSource(["Angular", "NestJS"], http).fetch()
    assert len(http.calls) == 1  # no more requests after a refusal


def test_build_sources_takes_himalayas_settings_from_the_config():
    import yaml

    from jobbot.__main__ import ROOT, build_sources
    from jobbot.state import State

    config = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    config = {"himalayas": {**config["himalayas"], "enabled": True}}  # off in the bot since 26.10
    [himalayas] = build_sources(config, State())
    assert himalayas.queries == ["Angular", "NestJS"]
    assert himalayas.country == "BY"
