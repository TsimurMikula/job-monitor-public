import json
from datetime import datetime, timedelta, timezone

from jobbot.state import ChannelState, State
from jobbot.state_store import load_state, save_state

MINSK = timezone(timedelta(hours=3))


def test_state_survives_save_and_load(tmp_path):
    state = State(next_run=datetime(2026, 10, 23, 15, 40, tzinfo=MINSK))
    state.mark_seen("habr:1", datetime(2026, 10, 23, 13, 0, tzinfo=MINSK))
    habr = state.source("habr")
    habr.bootstrapped, habr.failures = True, 2
    habr.paused_until = datetime(2026, 10, 24, 13, 0, tzinfo=MINSK)
    state.source("linkedin").next_visit = datetime(2026, 10, 24, 1, 30, tzinfo=MINSK)
    state.source("linkedin").cursor = 2

    save_state(state, tmp_path / "state.json")

    assert load_state(tmp_path / "state.json") == state


def test_reminder_marks_survive_save_and_load_and_old_files_still_load(tmp_path):
    state = State(reminded={"2026-10-23-acme@2026-11-02": datetime(2026, 11, 2, 9, 0, tzinfo=MINSK)})
    save_state(state, tmp_path / "state.json")
    assert load_state(tmp_path / "state.json") == state

    (tmp_path / "old.json").write_text('{"seen": {}, "next_run": null}', encoding="utf-8")
    assert load_state(tmp_path / "old.json").reminded == {}


def test_missing_file_means_fresh_state(tmp_path):
    assert load_state(tmp_path / "nope.json") == State()


def test_channel_state_and_dedup_keys_survive_save_and_load(tmp_path):
    seen_at = datetime(2026, 10, 23, 13, 0, tzinfo=MINSK)
    state = State(
        channels={"jsdevjob": ChannelState(last_visit=seen_at, last_post_id=2502, posts=7, passed=2, sent=1),
                  "fresh": ChannelState()},
        dups={"url:habr:1000167916": {"habr": seen_at, "telegram:jsdevjob": seen_at}},
    )

    save_state(state, tmp_path / "state.json")

    assert load_state(tmp_path / "state.json") == state


def test_vacancies_waiting_for_the_llm_survive_save_and_load(tmp_path):
    from jobbot.state import Pending
    from jobbot.vacancy import Vacancy
    at = datetime(2026, 10, 23, 13, 0, tzinfo=MINSK)
    waiting = Vacancy(
        source="telegram", source_id="jsdevjob/2503", url="https://t.me/jsdevjob/2503", title="Angular dev",
        company=None, location="Минск", remote=None, text="Angular, RxJS", posted_at=at,
        skills=["Angular"], links=["https://career.habr.com/vacancies/1"],
    )
    state = State(pending=[Pending(waiting, at, failures=2),
                           Pending(Vacancy("habr", "1", "u", "t", "c", None, True, "", None), at)])

    save_state(state, tmp_path / "state.json")

    assert load_state(tmp_path / "state.json") == state


def test_maybe_digest_queue_survives_save_and_load_and_old_files_still_load(tmp_path):
    from datetime import date

    from jobbot.state import Maybe
    from jobbot.vacancy import Vacancy

    v = Vacancy("habr", "1", "https://career.habr.com/vacancies/1", "Angular", "ACME", None, True, "text",
                datetime(2026, 10, 25, 10, 0, tzinfo=MINSK))
    at = datetime(2026, 10, 26, 12, 0, tzinfo=MINSK)
    state = State(maybe=[Maybe(v, "неясен формат", "openai/gpt-oss-20b", at, tracks=("angular", "ai"))],
                  last_digest=date(2026, 10, 25))
    save_state(state, tmp_path / "state.json")
    assert load_state(tmp_path / "state.json") == state

    (tmp_path / "old.json").write_text('{"seen": {}, "next_run": null}', encoding="utf-8")
    old = load_state(tmp_path / "old.json")
    assert old.maybe == [] and old.last_digest is None


def test_maybe_saved_before_the_tracks_belongs_to_the_main_track(tmp_path):
    from jobbot.state import Maybe
    from jobbot.vacancy import Vacancy

    at = datetime(2026, 11, 30, 12, 0, tzinfo=MINSK)
    path = tmp_path / "state.json"
    save_state(State(maybe=[Maybe(Vacancy("habr", "1", "u", "t", "c", None, True, "", None), "s", "m", at)]), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["maybe"][0]["tracks"]
    path.write_text(json.dumps(data), encoding="utf-8")

    assert load_state(path).maybe[0].tracks == ("angular",)


def test_scoring_tracks_survive_save_and_load_and_old_files_still_load(tmp_path):
    at = datetime(2026, 12, 2, 13, 0, tzinfo=MINSK)
    state = State(scored={"habr:1": {"angular": at, "ai": at}, "ct:acme|вайбкодер": {"ai": at}})
    state.mark_seen("habr:1", at)
    save_state(state, tmp_path / "state.json")

    saved = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert saved["scored"]["habr:1"] == {"ai": at.isoformat(), "angular": at.isoformat()}
    assert saved["seen"] == {"habr:1": at.isoformat()}  # `seen` keeps its old shape
    assert load_state(tmp_path / "state.json") == state

    (tmp_path / "old.json").write_text('{"seen": {"habr:1": "2026-11-29T10:00:00+03:00"}, "next_run": null}',
                                       encoding="utf-8")
    old = load_state(tmp_path / "old.json")
    assert old.scored == {} and old.is_seen("habr:1")


def test_the_previous_loader_reads_a_new_file(tmp_path):
    """Rolling the bot back must work: the old load_state reads only the keys it knows, `scored` is ignored."""
    at = datetime(2026, 12, 2, 13, 0, tzinfo=MINSK)
    save_state(State(seen={"habr:1": at}, scored={"habr:1": {"ai": at}}), tmp_path / "state.json")
    data = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    data.pop("scored")
    (tmp_path / "before.json").write_text(json.dumps(data), encoding="utf-8")

    assert load_state(tmp_path / "before.json") == State(seen={"habr:1": at})
