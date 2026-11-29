import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobbot.http import SourceRefused
from jobbot.sources.telegram import TelegramSource, parse_channel_page, pick_channels
from jobbot.state import ChannelState, State

FIXTURES = Path(__file__).parent / "fixtures" / "raw" / "telegram"


def page(handle: str) -> str:
    return (FIXTURES / f"{handle}.html").read_text(encoding="utf-8")


def test_parses_vacancy_posts_from_saved_channel_page():
    vacancies = parse_channel_page(page("jsdevjob"), "jsdevjob")

    assert len(vacancies) == 15
    first = vacancies[0]
    assert first.key == "telegram:jsdevjob/2479"
    assert first.url == "https://t.me/jsdevjob/2479"
    assert first.title == "TeamLead Vue-разработчик"
    assert first.posted_at == datetime(2026, 8, 11, 18, 5, 7, tzinfo=timezone.utc)
    assert "YCLIENTS — лидер рынка онлайн-записи" in first.text
    assert "Требования:\n— Гибкость:" in first.text
    assert "https://career.habr.com/vacancies/1000167916" in first.links


def test_drops_resume_posts():
    vacancies = parse_channel_page(page("angular_jobs_feed"), "angular_jobs_feed")

    assert len(vacancies) == 2
    assert all("#резюме" not in v.text for v in vacancies)


def test_title_skips_hashtag_line_and_reads_company_line_above_role():
    angular = parse_channel_page(page("angular_jobs_feed"), "angular_jobs_feed")[0]
    rambler = parse_channel_page(page("JScript_jobs"), "JScript_jobs")[0]

    assert angular.title == "Senior Frontend Developer — Angular & TypeScript"
    assert rambler.title == "Fulstack-разработчик Python, Vue.js (инфраструктурные сервисы)"
    assert rambler.company == "Rambler&Co"


NOW = datetime(2026, 10, 23, 13, 0, tzinfo=timezone(timedelta(hours=3)))


def channel(handle, tier="normal", status="active"):
    return {"handle": handle, "status": status, "tier": tier}


def visited(hours_ago):
    return ChannelState(last_visit=NOW - timedelta(hours=hours_ago))


def test_picks_only_active_channels_that_are_due_by_tier():
    registry = [
        channel("fresh"), channel("reserve_one", status="reserve"), channel("gone", status="rejected"),
        channel("high_7h", tier="high"), channel("high_3h", tier="high"),
        channel("normal_7h"), channel("normal_23h"),
        channel("rare_30h", tier="rare"), channel("rare_47h", tier="rare"),
    ]
    states = {
        "high_7h": visited(7), "high_3h": visited(3), "normal_7h": visited(7), "normal_23h": visited(23),
        "rare_30h": visited(30), "rare_47h": visited(47),
    }

    picked = pick_channels(registry, states, NOW, limit=5, rng=random.Random(1))

    assert sorted(picked) == ["fresh", "high_7h", "normal_23h", "rare_47h"]


def test_at_most_limit_channels_and_most_overdue_first():
    registry = [channel(f"c{i}") for i in range(8)]
    states = {f"c{i}": visited(21 + i) for i in range(8)}  # c7 waited longest

    picked = pick_channels(registry, states, NOW, limit=5, rng=random.Random(1))

    assert sorted(picked) == ["c3", "c4", "c5", "c6", "c7"]


class FakeHttp:
    """Serves saved t.me/s pages; `pages` maps handle -> html."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def get(self, url, referer=None):
        self.urls.append(url)
        handle = url.rsplit("/", 1)[1]
        return type("Response", (), {"text": self.pages[handle]})


def telegram_source(registry, state, pages, limit=5):
    return TelegramSource(registry, state, FakeHttp(pages), limit=limit, now=lambda: NOW, rng=random.Random(1))


def test_first_visit_of_a_channel_only_remembers_its_posts():
    state = State()
    source = telegram_source([channel("jsdevjob")], state, {"jsdevjob": page("jsdevjob")})

    vacancies = source.fetch()

    assert len(vacancies) == 15
    assert all(state.is_seen(v.key) for v in vacancies)
    assert state.channels["jsdevjob"] == ChannelState(last_visit=NOW, last_post_id=2502, posts=0)


def test_next_visit_counts_new_posts_and_leaves_them_unseen():
    state = State(channels={"jsdevjob": ChannelState(last_visit=NOW - timedelta(days=2), last_post_id=2500)})
    source = telegram_source([channel("jsdevjob")], state, {"jsdevjob": page("jsdevjob")})

    vacancies = source.fetch()

    assert len(vacancies) == 15
    assert [v.key for v in vacancies if not state.is_seen(v.key)][-2:] == ["telegram:jsdevjob/2501",
                                                                         "telegram:jsdevjob/2502"]
    assert state.channels["jsdevjob"].posts == 2
    assert state.channels["jsdevjob"].last_post_id == 2502


def test_reads_one_page_per_channel_and_at_most_limit_channels():
    registry = [channel(f"c{i}") for i in range(7)]
    pages = {f"c{i}": page("rabotafrontend") for i in range(7)}
    http_source = telegram_source(registry, State(), pages, limit=5)

    http_source.fetch()

    assert len(http_source.http.urls) == 5
    assert all(u.startswith("https://t.me/s/c") for u in http_source.http.urls)


def test_page_without_posts_where_posts_were_before_stops_the_source():
    state = State(channels={"jsdevjob": ChannelState(last_visit=NOW - timedelta(days=2), last_post_id=2500)})
    source = telegram_source([channel("jsdevjob")], state, {"jsdevjob": "<html><body>Log in</body></html>"})

    with pytest.raises(SourceRefused):
        source.fetch()


def test_drops_posts_that_open_with_resume_without_a_hashtag():
    vacancies = parse_channel_page(page("javascript_jobs_feed"), "javascript_jobs_feed")

    assert not [v.title for v in vacancies if "Резюме" in v.title]
    assert any(v.title.startswith("Вакансия Full-stack AI Engineer") for v in vacancies)
