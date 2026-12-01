"""Two tracks in one search (skill poisk): Angular (`verdict`) and AI (`verdict_ai`, config/ai-profile.md).
What was judged only for Angular — by the bot or by searches before the AI track — is new for the AI track."""

from datetime import date, datetime
from pathlib import Path

from jobbot.applications import Application, load_applications
from jobbot.search import known, known_index, remember
from test_run import MINSK

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=MINSK)
EMPTY = {"last_run": None, "vacancies": {}}


def card(url, company="ACME", title="AI-разработчик", **fields):
    return {"url": url, "company": company, "title": title, **fields}


def test_vacancy_the_bot_saw_is_new_for_the_ai_track():
    state = {"seen": {"habr:5": "…"}, "dups": {}}

    assert known(card("https://career.habr.com/vacancies/5"), known_index(EMPTY, [], state)) == "бот"
    assert known(card("https://career.habr.com/vacancies/5"), known_index(EMPTY, [], state, track="ai")) is None


def test_search_before_the_ai_track_counts_only_for_angular():
    angular_only = {"last_run": None, "vacancies": {"hh:1": {"date": "2026-11-26", "verdict": "❌", "title": "AI",
                                                             "company": "ACME", "url": "https://hh.ru/vacancy/1"}}}
    both = remember(EMPTY, [card("https://hh.ru/vacancy/2", verdict="skip", verdict_ai="✅")], NOW)

    assert known(card("https://hh.ru/vacancy/1"), known_index(angular_only, [], None, track="ai")) is None
    assert known(card("https://hh.ru/vacancy/2"), known_index(both, [], None, track="ai")) == "поиск 2026-11-29 ✅"


def test_an_application_is_known_for_every_track():
    a = Application(id="x", date=date(2026, 11, 20), company="ACME", title="AI-разработчик",
                    url="https://hh.ru/vacancy/3", channel="form", track="ai", resume="hh: AI-разработчик")

    assert known(card("https://rabota.by/vacancy/3"), known_index(EMPTY, [a], None, track="ai")) == "отклик 2026-11-20"


def test_remember_keeps_the_other_tracks_verdict_and_reason():
    first = remember(EMPTY, [card("https://hh.ru/vacancy/4", verdict="❌", verdict_ai="✅", reason="Claude Code")],
                     NOW)
    again = remember(first, [card("https://hh.ru/vacancy/4")], NOW)["vacancies"]["hh:4"]

    assert again["verdict"] == "❌" and again["verdict_ai"] == "✅" and again["reason"] == "Claude Code"


def test_new_card_without_a_verdict_is_skip():
    assert remember(EMPTY, [card("https://hh.ru/vacancy/5")], NOW)["vacancies"]["hh:5"]["verdict"] == "skip"


def test_applications_record_the_track_and_the_resume(tmp_path: Path):
    path = tmp_path / "applications.yaml"
    path.write_text("applications:\n"
                    "  - {id: a, date: 2026-11-20, company: A, title: T, url: u, channel: form}\n"
                    "  - {id: b, date: 2026-11-20, company: B, title: T, url: u, channel: form, track: ai,"
                    " resume: 'PDF Petrov_Ivan_AI_Developer_CV'}\n", encoding="utf-8")
    old, new = load_applications(path)

    assert (old.track, old.resume) == ("angular", "")
    assert (new.track, new.resume) == ("ai", "PDF Petrov_Ivan_AI_Developer_CV")
