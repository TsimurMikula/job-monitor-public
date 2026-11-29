from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from pathlib import Path

import pytest

from jobbot.http import SourceRefused
from jobbot.state import State
from jobbot.sources.linkedin import LinkedInSource, parse_linkedin_cards, parse_linkedin_description

FIXTURES = Path(__file__).parent / "fixtures" / "linkedin"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


RAW_SEARCH = Path(__file__).parent / "fixtures" / "raw" / "linkedin" / "guest_search.html"  # runner, 24.10


def test_parses_search_cards_from_saved_page():
    cards = parse_linkedin_cards(RAW_SEARCH.read_text(encoding="utf-8"))
    assert len(cards) == 10
    first = cards[0]
    assert first.key == "linkedin:4466340411"
    assert first.url == "https://www.linkedin.com/jobs/view/4466340411"
    assert first.title == "Senior Angular Developer"
    assert first.company == "Inetum"
    assert first.location == "Лиссабон, Лисбоа, Португалия"
    assert first.posted_at == datetime(2026, 10, 24, tzinfo=timezone.utc)
    deloitte = cards[7]
    assert deloitte.title == "Frontend (Angular) Developer | Poland"
    assert deloitte.company == "Deloitte"
    assert deloitte.posted_at == datetime(2026, 10, 23, tzinfo=timezone.utc)


def test_page_without_cards_gives_nothing():
    assert parse_linkedin_cards("<html><body>Sign in to see more jobs</body></html>") == []


def test_reads_description_from_job_page_one_item_per_line():
    lines = parse_linkedin_description(_read("sample_view.html")).splitlines()
    assert lines[0] == "About the role"
    assert "3+ years with Angular and TypeScript" in lines
    assert "Fully remote within the EU." in lines
    assert lines[-1] == "English: B2, daily calls with the client."  # nested divs do not end it early


def test_job_page_without_description_gives_empty_text():
    assert parse_linkedin_description("<html><body>Join LinkedIn</body></html>") == ""


def _cards(ids) -> str:
    return "".join(
        f'<div class="base-search-card" data-entity-urn="urn:li:jobPosting:{i}">'
        f'<h3 class="base-search-card__title">Angular Developer {i}</h3></div>' for i in ids
    )


class FakeHttp:
    """Search pages by keywords (default: the saved page); job pages by id.
    `final_url` imitates a redirect (to the login wall); `refuse` holds job ids that answer 429."""

    def __init__(self, pages=None, final_url=None, refuse=()):
        self.pages = pages
        self.final_url = final_url
        self.refuse = set(refuse)
        self.calls = []

    def get(self, url, referer=None):
        self.calls.append((url, referer))
        if "/jobs/view/" in url:
            job_id = url.rsplit("/", 1)[1]
            if job_id in self.refuse:
                raise SourceRefused(f"HTTP 429 on {url}")
            text = _read("sample_view.html")
        elif self.pages is None:
            text = RAW_SEARCH.read_text(encoding="utf-8")
        else:
            text = self.pages.get(parse_qs(urlparse(url).query)["keywords"][0], "")
        return type("Response", (), {"text": text, "url": self.final_url or url})


SEARCHES = [
    {"keywords": "Angular", "location": "European Union", "remote": True},
    {"keywords": "Angular", "location": "Belarus", "remote": False},
    {"keywords": "NestJS", "location": "European Union", "remote": True},
]


def _source(http, state=None, searches=SEARCHES):
    return LinkedInSource(searches, state or State(), http)


def _query(call):
    return parse_qs(urlparse(call[0]).query)


def test_a_visit_reads_one_search_page_of_remote_jobs_in_the_eu():
    http = FakeHttp()
    vacancies = _source(http).fetch()
    assert len(vacancies) == 10
    assert len(http.calls) == 1  # the saved page is full, still no second page
    query = _query(http.calls[0])
    assert query["keywords"] == ["Angular"] and query["location"] == ["European Union"]
    assert query["f_WT"] == ["2"]  # remote only
    assert all(v.remote is True for v in vacancies)
    assert "Angular" in vacancies[0].text  # found by the query: lets the prefilter keep "Frontend Engineer"


def test_visits_take_the_searches_in_turn_and_start_over():
    http, state = FakeHttp(), State()
    for _ in range(4):
        _source(http, state).fetch()
    assert [(q["keywords"][0], q["location"][0]) for q in map(_query, http.calls)] == [
        ("Angular", "European Union"), ("Angular", "Belarus"), ("NestJS", "European Union"),
        ("Angular", "European Union"),
    ]


def test_search_without_remote_flag_takes_offices_too():
    http, state = FakeHttp(), State()
    _source(http, state).fetch()
    vacancies = _source(http, state).fetch()  # Belarus: offices in Minsk are fine
    assert "f_WT" not in _query(http.calls[1])
    assert all(v.remote is None for v in vacancies)
    assert "удалённо" not in vacancies[0].text


def test_empty_search_page_is_just_no_vacancies():
    http = FakeHttp(pages={})
    assert _source(http).fetch() == []


def test_login_wall_is_a_refusal_and_the_next_visit_takes_the_next_search():
    http, state = FakeHttp(final_url="https://www.linkedin.com/authwall?trk=bf&sessionRedirect=x"), State()
    with pytest.raises(SourceRefused):
        _source(http, state).fetch()
    http.final_url = None
    _source(http, state).fetch()
    assert _query(http.calls[1])["location"] == ["Belarus"]


def _card(job_id="4477903012"):
    http = FakeHttp(pages={"Angular": _cards([job_id])})
    return _source(http).fetch()[0]


def test_details_add_the_job_description_opened_from_the_search_page():
    http = FakeHttp()
    v = _source(http).details(_card())
    assert v.text.startswith("LinkedIn: найдено по запросу «Angular»")
    assert "3+ years with Angular and TypeScript" in v.text
    url, referer = http.calls[0]
    assert url == "https://www.linkedin.com/jobs/view/4477903012"
    assert referer and referer.startswith("https://www.linkedin.com/jobs/search")


def test_details_open_at_most_three_job_pages_per_visit():
    http = FakeHttp()
    source = _source(http)
    results = [source.details(_card(str(i))) for i in range(4)]
    assert len(http.calls) == 3
    assert "Angular and TypeScript" not in results[3].text


def test_details_stop_after_the_site_refuses():
    http = FakeHttp(refuse={"1"})
    source = _source(http)
    with pytest.raises(SourceRefused):
        source.details(_card("1"))
    after = source.details(_card("2"))
    assert len(http.calls) == 1
    assert "Angular and TypeScript" not in after.text
