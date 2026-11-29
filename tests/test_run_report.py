"""run_once -> RunReport.sources: what each source gave in this run."""

from dataclasses import replace
from datetime import timedelta

from jobbot.http import SourceRefused
from jobbot.run import run_once
from jobbot.state import Pending
from test_run_scoring import FakeScorer, assessment
from test_run import NOW, RULES, FakeSender, FakeSource, bootstrapped_state, vacancy


def test_report_counts_collected_new_passed_and_sent_per_source():
    state, sender = bootstrapped_state("habr", "telegram"), FakeSender()
    state.mark_seen("habr:old", NOW)
    habr = FakeSource("habr", [vacancy("old"), vacancy("1"), vacancy("2", title="React-разработчик")])
    telegram = FakeSource("telegram", [vacancy("ch/1", title="Senior Angular Developer", source="telegram")])

    report = run_once([habr, telegram], state, sender, RULES, NOW)

    h, t = report.sources["habr"], report.sources["telegram"]
    assert (h.collected, h.new, h.passed, h.sent, h.error) == (3, 2, 1, 1, None)
    assert (t.collected, t.new, t.passed, t.sent, t.error) == (1, 1, 1, 1, None)


def test_sent_and_llm_rejected_from_the_queue_count_for_the_vacancy_source():
    state, sender = bootstrapped_state("habr"), FakeSender()
    state.pending.append(Pending(vacancy("42", title="Frontend Engineer (Angular)", source="linkedin"), NOW))
    scorer = FakeScorer({"Angular для США": assessment("no", failed=["spoken_english"])})
    habr = FakeSource("habr", [vacancy("1"), vacancy("2", title="Angular для США")])

    report = run_once([habr], state, sender, RULES, NOW, scorer=scorer)

    h, li = report.sources["habr"], report.sources["linkedin"]
    assert (h.collected, h.new, h.passed, h.sent, h.llm_rejected) == (2, 2, 2, 1, 1)
    assert (li.collected, li.sent, li.llm_rejected) == (0, 1, 0)


def test_report_shows_the_error_of_a_failed_source_and_why_a_source_was_skipped():
    state, sender = bootstrapped_state("habr", "linkedin", "himalayas"), FakeSender()
    state.source("linkedin").paused_until = NOW + timedelta(hours=5)
    state.source("himalayas").next_visit = NOW + timedelta(hours=1)
    habr = FakeSource("habr", SourceRefused("HTTP 403"))

    report = run_once([habr, FakeSource("linkedin"), FakeSource("himalayas")], state, sender, RULES, NOW)

    assert report.sources["habr"].error == "HTTP 403"
    assert report.sources["linkedin"].skipped == "пауза до 23.10 18:00"
    assert report.sources["himalayas"].skipped == "не раньше 23.10 14:00"
    assert report.sources["habr"].skipped is None


def test_linkedin_card_that_is_not_a_developer_role_never_reaches_the_llm_queue():
    state, sender = bootstrapped_state("linkedin"), FakeSender()
    note = "LinkedIn: найдено по запросу «Angular», Республика Беларусь"
    cards = [replace(vacancy("1", title="Ведущий юрисконсульт", source="linkedin"), text=note),
             replace(vacancy("2", title="Frontend Engineer", source="linkedin"), text=note)]

    report = run_once([FakeSource("linkedin", cards)], state, sender, RULES, NOW, scorer=FakeScorer(down=True))

    assert [p.vacancy.key for p in state.pending] == ["linkedin:2"]
    assert ("linkedin:1", "role") in report.rejected
    assert report.sources["linkedin"].passed == 1
