from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobbot.prefilter import load_rules
from jobbot.profile import load_profile
from jobbot.run import run_once
from jobbot.state import State
from jobbot.vacancy import Vacancy

CONFIG = Path(__file__).parents[1] / "config"
RULES = load_rules(CONFIG / "filters.yaml", load_profile(CONFIG / "profile.md"))
MINSK = timezone(timedelta(hours=3))
NOW = datetime(2026, 10, 23, 13, 0, tzinfo=MINSK)


def vacancy(source_id, title="Angular-разработчик", posted_at=NOW, source="habr"):
    return Vacancy(
        source=source, source_id=source_id, url=f"https://example.com/{source_id}", title=title,
        company="ACME", location=None, remote=True, text="", posted_at=posted_at, skills=[],
    )


class FakeSource:
    def __init__(self, name, *batches):
        self.name = name
        self.batches = list(batches)
        self.calls = 0

    def fetch(self):
        self.calls += 1
        batch = self.batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


class FakeSender:
    def __init__(self, fail_on=()):
        self.sent = []
        self.fail_on = fail_on

    def send(self, text):
        if any(marker in text for marker in self.fail_on):
            raise RuntimeError("telegram down")
        self.sent.append(text)


def vacancy_messages(sender):
    return [m for m in sender.sent if "example.com" in m]


def test_first_run_of_a_source_only_remembers_vacancies():
    state, sender = State(), FakeSender()
    source = FakeSource("habr", [vacancy("1"), vacancy("2")])

    run_once([source], state, sender, RULES, NOW)

    assert vacancy_messages(sender) == []
    assert state.is_seen("habr:1") and state.is_seen("habr:2")


def test_new_vacancy_is_sent_once_and_never_again():
    state, sender = State(), FakeSender()
    source = FakeSource("habr", [vacancy("1")], [vacancy("1"), vacancy("2")], [vacancy("1"), vacancy("2")])

    run_once([source], state, sender, RULES, NOW)
    run_once([source], state, sender, RULES, NOW + timedelta(hours=4))
    run_once([source], state, sender, RULES, NOW + timedelta(hours=8))

    messages = vacancy_messages(sender)
    assert len(messages) == 1
    assert "https://example.com/2" in messages[0]


def bootstrapped_state(*sources):
    state = State()
    for name in sources:
        state.source(name).bootstrapped = True
    return state


def test_rejected_vacancy_is_reported_with_reason_and_not_sent():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [vacancy("1", title="Разработчик ERP")])

    report = run_once([source], state, sender, RULES, NOW)

    assert vacancy_messages(sender) == []
    assert report.rejected == [("habr:1", "stack")]
    assert state.is_seen("habr:1")


def test_vacancy_is_retried_next_run_when_telegram_fails():
    state = bootstrapped_state("habr")
    source = FakeSource("habr", [vacancy("1")], [vacancy("1")])

    run_once([source], state, FakeSender(fail_on=["example.com/1"]), RULES, NOW)
    assert not state.is_seen("habr:1")

    sender = FakeSender()
    run_once([source], state, sender, RULES, NOW + timedelta(hours=4))
    assert len(vacancy_messages(sender)) == 1


def test_vacancy_older_than_a_week_is_not_sent_but_a_few_days_old_one_is():
    """A week, so a few days of downtime lose nothing."""
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [vacancy("1", posted_at=NOW - timedelta(days=8)),
                                 vacancy("2", posted_at=NOW - timedelta(days=6))])

    run_once([source], state, sender, RULES, NOW)

    assert len(vacancy_messages(sender)) == 1 and "example.com/2" in vacancy_messages(sender)[0]
    assert state.is_seen("habr:1")


def service_messages(sender):
    return [m for m in sender.sent if m.startswith("⚠️")]


def test_failing_source_does_not_stop_others_and_raises_an_alert():
    state, sender = bootstrapped_state("habr", "telegram"), FakeSender()
    broken = FakeSource("habr", RuntimeError("HTTP 429"))
    healthy = FakeSource("telegram", [vacancy("7", source="telegram")])

    run_once([broken, healthy], state, sender, RULES, NOW)

    assert len(vacancy_messages(sender)) == 1
    [alert] = service_messages(sender)
    assert "habr" in alert and "HTTP 429" in alert and "24.10 01:00" in alert


def test_source_pauses_longer_after_each_failure_and_resets_on_success():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", RuntimeError("403"), RuntimeError("403"), RuntimeError("403"), [], [])

    run_once([source], state, sender, RULES, NOW)  # fail 1 -> pause 12 h
    run_once([source], state, sender, RULES, NOW + timedelta(hours=11))  # still paused
    assert source.calls == 1

    run_once([source], state, sender, RULES, NOW + timedelta(hours=12))  # fail 2 -> pause 24 h
    run_once([source], state, sender, RULES, NOW + timedelta(hours=35))  # still paused
    assert source.calls == 2

    run_once([source], state, sender, RULES, NOW + timedelta(hours=36))  # fail 3 -> pause 72 h
    run_once([source], state, sender, RULES, NOW + timedelta(hours=107))  # still paused
    assert source.calls == 3

    run_once([source], state, sender, RULES, NOW + timedelta(hours=108))  # success
    run_once([source], state, sender, RULES, NOW + timedelta(hours=111))  # not paused any more
    assert source.calls == 5


def test_alert_when_source_returns_nothing_three_runs_in_a_row():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [], [], [], [])

    for i in range(2):
        run_once([source], state, sender, RULES, NOW + timedelta(hours=4 * i))
    assert service_messages(sender) == []

    run_once([source], state, sender, RULES, NOW + timedelta(hours=8))
    [alert] = service_messages(sender)
    assert "habr" in alert and "3" in alert

    run_once([source], state, sender, RULES, NOW + timedelta(hours=12))
    assert len(service_messages(sender)) == 1  # alert once, not every run


def test_forgets_vacancies_seen_more_than_60_days_ago():
    state = bootstrapped_state("habr")
    state.mark_seen("habr:old", NOW - timedelta(days=61))
    state.mark_seen("habr:recent", NOW - timedelta(days=59))

    run_once([FakeSource("habr", [vacancy("1")])], state, FakeSender(), RULES, NOW)

    assert not state.is_seen("habr:old")
    assert state.is_seen("habr:recent")


def tg_post(source_id, text="Angular-разработчик, удалённо", links=(), title="Angular-разработчик", company=None,
            posted_at=NOW):
    return replace(vacancy(source_id, title=title, source="telegram", posted_at=posted_at),
                   url=f"https://t.me/{source_id}",
                   company=company, text=text, links=list(links))


def test_channel_post_linking_to_an_already_sent_habr_vacancy_is_not_sent_again():
    state, sender = bootstrapped_state("habr", "telegram"), FakeSender()
    habr = replace(vacancy("1000167916"), url="https://career.habr.com/vacancies/1000167916")
    post = tg_post("jsdevjob/2479", links=["https://getmatch.ru/x", "https://career.habr.com/vacancies/1000167916"])

    run_once([FakeSource("habr", [habr]), FakeSource("telegram", [post])], state, sender, RULES, NOW)

    assert len(sender.sent) == 1 and "career.habr.com" in sender.sent[0]
    assert state.is_seen(post.key)


def test_same_post_in_two_channels_and_same_hh_link_are_sent_once():
    state, sender = bootstrapped_state("telegram"), FakeSender()
    text = "Ищем Angular-разработчика в продуктовую команду, удалённо из РБ"
    posts = [
        tg_post("chan_a/10", text=text), tg_post("chan_b/77", text=f"🔥 {text}"),
        tg_post("chan_a/11", text="Angular dev 1", links=["https://hh.ru/vacancy/123?from=tg"]),
        tg_post("chan_c/5", text="Angular dev 2", links=["https://minsk.hh.ru/vacancy/123"]),
    ]

    run_once([FakeSource("telegram", posts)], state, sender, RULES, NOW)

    assert [m.rsplit("\n", 1)[1] for m in sender.sent] == ["https://t.me/chan_a/10", "https://t.me/chan_a/11"]


def test_same_company_and_title_from_another_source_is_a_duplicate_for_14_days():
    state, sender = bootstrapped_state("habr", "telegram"), FakeSender()
    run_once([FakeSource("habr", [vacancy("1", title="Angular Developer")])], state, sender, RULES, NOW)

    day13, day15 = NOW + timedelta(days=13), NOW + timedelta(days=15)
    later = [tg_post("chan_a/1", title="Angular developer", company="acme", text="Angular developer в ACME",
                     posted_at=day13)]
    run_once([FakeSource("telegram", later)], state, sender, RULES, day13)
    much_later = [tg_post("chan_a/2", title="Angular developer", company="acme", text="Снова Angular developer",
                          posted_at=day15)]
    run_once([FakeSource("telegram", much_later)], state, sender, RULES, day15)

    assert [m.rsplit("\n", 1)[1] for m in sender.sent] == ["https://example.com/1", "https://t.me/chan_a/2"]


def test_counts_per_channel_posts_that_passed_the_filter_and_were_sent():
    state, sender = bootstrapped_state("telegram"), FakeSender()
    posts = [tg_post("chan_a/1"), tg_post("chan_a/2", title="Python developer", text="Django, Python")]

    run_once([FakeSource("telegram", posts)], state, sender, RULES, NOW)

    assert (state.channels["chan_a"].passed, state.channels["chan_a"].sent) == (1, 1)


class RareSource(FakeSource):
    """Visited at most every `gap` (LinkedIn: 1-2 visits a day in random runs)."""

    def __init__(self, name, *batches, gap=timedelta(hours=10)):
        super().__init__(name, *batches)
        self.gap = gap

    def visit_gap(self):
        return self.gap


def test_rare_source_is_skipped_until_its_next_visit_without_empty_run_alerts():
    state, sender = bootstrapped_state("linkedin"), FakeSender()
    source = RareSource("linkedin", [vacancy("1", source="linkedin")], [vacancy("2", source="linkedin")])
    run_once([source], state, sender, RULES, NOW)
    for hours in (3, 6, 9):  # runs before the gap is over: no visit, no alert
        run_once([source], state, sender, RULES, NOW + timedelta(hours=hours))
    assert source.calls == 1
    assert service_messages(sender) == []
    run_once([source], state, sender, RULES, NOW + timedelta(hours=10))
    assert source.calls == 2
    assert len(vacancy_messages(sender)) == 2


def test_rare_source_waits_for_its_gap_after_a_refusal_too():
    state, sender = bootstrapped_state("linkedin"), FakeSender()
    source = RareSource("linkedin", RuntimeError("HTTP 429"), [], gap=timedelta(hours=14))
    run_once([source], state, sender, RULES, NOW)
    run_once([source], state, sender, RULES, NOW + timedelta(hours=12))  # pause over, gap not yet
    assert source.calls == 1
    run_once([source], state, sender, RULES, NOW + timedelta(hours=14))
    assert source.calls == 2
