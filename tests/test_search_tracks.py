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


# --- what the bot's LLM scored by the AI profile (`scored` in the bot's state) ---

def test_vacancy_the_bot_scored_for_ai_is_known_by_link_and_by_company_title():
    state = {"seen": {"habr:5": "…"}, "dups": {},
             "scored": {"habr:5": {"ai": "…"}, "ct:acme|вайбкодер": {"ai": "…"}}}
    ai = known_index(EMPTY, [], state, track="ai")

    assert known(card("https://career.habr.com/vacancies/5"), ai) == "бот, AI"
    assert known(card("https://t.me/somechannel/9", company="Acme", title="Вайбкодер"), ai) == "бот, AI"
    assert known(card("https://career.habr.com/vacancies/6"), ai) is None


def test_vacancy_the_bot_scored_for_angular_only_is_new_for_the_ai_track():
    state = {"seen": {"habr:5": "…"}, "dups": {"url:habr:5": {"habr": "…"}},
             "scored": {"habr:5": {"angular": "…"}, "url:habr:5": {"angular": "…"}}}

    assert known(card("https://career.habr.com/vacancies/5"), known_index(EMPTY, [], state)) == "бот"
    assert known(card("https://career.habr.com/vacancies/5"), known_index(EMPTY, [], state, track="ai")) is None


def test_old_bot_state_without_scored_counts_nothing_for_ai():
    state = {"seen": {"habr:5": "…"}, "dups": {}}
    assert known_index(EMPTY, [], state, track="ai") == {}


def test_check_skips_for_ai_what_the_bot_scored_for_ai(tmp_path, monkeypatch, capsys):
    """End to end: the bot's run -> state.json -> `jobbot.search check` for two AI cards."""
    import json
    import sys

    from jobbot import search
    from jobbot.run import run_once
    from jobbot.state_store import save_state
    from test_run import NOW as RUN_AT
    from test_run import RULES, FakeSender, FakeSource, bootstrapped_state, vacancy
    from test_run_scoring import FakeScorer

    state = bootstrapped_state("habr")
    run_once([FakeSource("habr", [vacancy("1", title="Вайбкодер"), vacancy("2")])], state, FakeSender(), RULES,
             RUN_AT, scorer=FakeScorer())
    save_state(state, tmp_path / "state.json")
    saved = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    cards = tmp_path / "cards.json"
    cards.write_text(json.dumps([card("https://career.habr.com/vacancies/1", title="Вайбкодер", track="ai"),
                                 card("https://career.habr.com/vacancies/2", title="Angular-разработчик",
                                      track="ai")]), encoding="utf-8")
    monkeypatch.setattr(search, "bot_state", lambda: saved)
    monkeypatch.setattr(search, "SEARCH", tmp_path)
    monkeypatch.setattr(search, "ROOT", tmp_path)  # no config/applications.yaml there
    monkeypatch.setattr(sys, "argv", ["jobbot.search", "--dir", str(tmp_path), "check", str(cards)])

    search.main()

    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("KNOWN https://career.habr.com/vacancies/1") and "[бот, AI]" in out[0]
    assert out[1].startswith("NEW   https://career.habr.com/vacancies/2") and "[бот — только Angular]" in out[1]
    assert out[-1] == "new=1 known=1"
