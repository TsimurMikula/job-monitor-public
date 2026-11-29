"""run_once with the LLM scorer: budget, pending queue, fallback to an unscored digest."""

from dataclasses import replace
from datetime import timedelta

from jobbot.http import SourceRefused

from jobbot.run import run_once
from jobbot.scoring import Answer, Assessment, ScorerUnavailable
from jobbot.state import Maybe, Pending, State
from test_run import NOW, RULES, FakeSender, FakeSource, bootstrapped_state, vacancy, vacancy_messages


def assessment(verdict, failed=()):
    answers = {q: Answer("yes", "") for q in ("stack", "level", "location")}
    answers["spoken_english"] = Answer("yes" if "spoken_english" in failed else "no", "")
    return Assessment(verdict, answers, "summary", "openai/gpt-oss-120b", list(failed), [])


class FakeScorer:
    """Verdict by vacancy title; `down=True` makes every call fail like Groq being unavailable."""

    def __init__(self, verdicts=None, down=False):
        self.verdicts = verdicts or {}
        self.down = down
        self.scored = []

    def score(self, v):
        if self.down:
            raise ScorerUnavailable("120b: HTTP 503; 20b: HTTP 503")
        self.scored.append(v.source_id)
        return self.verdicts.get(v.title, assessment("fit"))


def test_scored_vacancy_is_sent_with_verdict_and_rejected_one_is_not():
    state, sender = bootstrapped_state("habr"), FakeSender()
    scorer = FakeScorer({"Angular для США": assessment("no", failed=["spoken_english"])})
    source = FakeSource("habr", [vacancy("1"), vacancy("2", title="Angular для США")])

    report = run_once([source], state, sender, RULES, NOW, scorer=scorer)

    messages = vacancy_messages(sender)
    assert len(messages) == 1 and "https://example.com/1" in messages[0] and "✅ Подходит" in messages[0]
    assert ("habr:2", "llm: spoken_english") in report.rejected
    assert state.is_seen("habr:2")
    assert report.scored == [("habr:1", "fit", "openai/gpt-oss-120b"), ("habr:2", "no", "openai/gpt-oss-120b")]


def test_over_budget_vacancies_wait_and_go_first_next_run():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer()
    source = FakeSource("habr", [vacancy("1"), vacancy("2"), vacancy("3")], [vacancy("4"), vacancy("5")])

    first = run_once([source], state, sender, RULES, NOW, scorer=scorer, budget=2)
    second = run_once([source], state, sender, RULES, NOW + timedelta(hours=4), scorer=scorer, budget=2)

    assert first.sent == ["habr:1", "habr:2"]
    assert second.sent == ["habr:3", "habr:4"]
    assert [p.vacancy.key for p in state.pending] == ["habr:5"]


def test_default_budget_is_twelve_scores_per_run():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer()
    source = FakeSource("habr", [vacancy(str(i)) for i in range(14)])

    run_once([source], state, sender, RULES, NOW, scorer=scorer)

    assert len(scorer.scored) == 12 and len(state.pending) == 2


def test_llm_down_keeps_vacancies_waiting_then_sends_one_unscored_digest_on_third_run():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer(down=True)
    source = FakeSource("habr", [vacancy("1"), vacancy("2")], [], [])

    runs = [run_once([source], state, sender, RULES, NOW + timedelta(hours=4 * i), scorer=scorer) for i in range(3)]

    assert runs[0].sent == [] and runs[1].sent == [] and len(state.pending) == 0
    assert any("120b: HTTP 503" in e for e in runs[0].errors)
    digest = vacancy_messages(sender)
    assert len(digest) == 1
    assert "без оценки нейросети" in digest[0]
    assert "https://example.com/1" in digest[0] and "https://example.com/2" in digest[0]
    assert runs[2].sent == ["habr:1", "habr:2"]


def test_vacancies_that_waited_while_llm_was_down_are_scored_when_it_is_back():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer(down=True)
    source = FakeSource("habr", [vacancy("1")], [])

    run_once([source], state, sender, RULES, NOW, scorer=scorer)
    scorer.down = False
    report = run_once([source], state, sender, RULES, NOW + timedelta(hours=4), scorer=scorer)

    assert report.sent == ["habr:1"] and "✅ Подходит" in vacancy_messages(sender)[0]


def test_telegram_failure_after_scoring_keeps_the_vacancy_waiting():
    state, scorer = bootstrapped_state("habr"), FakeScorer()
    source = FakeSource("habr", [vacancy("1")], [])

    first = run_once([source], state, FakeSender(fail_on=["example.com/1"]), RULES, NOW, scorer=scorer)
    second = run_once([source], state, FakeSender(), RULES, NOW + timedelta(hours=4), scorer=scorer)

    assert first.sent == [] and second.sent == ["habr:1"]


class DetailedSource(FakeSource):
    """A source that can add the full text of a vacancy; ids in `refuse` answer like a blocked site."""

    def __init__(self, name, batch, refuse=()):
        super().__init__(name, batch)
        self.refuse = set(refuse)
        self.detailed = []

    def details(self, v):
        self.detailed.append(v.source_id)
        if v.source_id in self.refuse:
            raise SourceRefused(f"HTTP 403 on {v.url}")
        return replace(v, text="полный текст")


def test_only_vacancies_that_pass_the_prefilter_get_full_text_before_scoring():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = DetailedSource("habr", [vacancy("1"), vacancy("2", title="React-разработчик")])

    run_once([source], state, sender, RULES, NOW, scorer=FakeScorer(), budget=0)

    assert source.detailed == ["1"]
    assert [(p.vacancy.key, p.vacancy.text) for p in state.pending] == [("habr:1", "полный текст")]


def test_refused_vacancy_page_keeps_short_text_and_does_not_pause_the_source():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = DetailedSource("habr", [vacancy("1"), vacancy("2")], refuse={"1"})

    report = run_once([source], state, sender, RULES, NOW, scorer=FakeScorer(), budget=0)

    assert [(p.vacancy.key, p.vacancy.text) for p in state.pending] == [("habr:1", ""), ("habr:2", "полный текст")]
    assert any("habr:1" in e and "403" in e for e in report.errors)
    assert state.source("habr").paused_until is None


# --- «maybe» goes to one daily digest (user, 26.10) ---

EVENING = NOW.replace(hour=19, minute=30)


def maybe_scorer(model="openai/gpt-oss-120b"):
    a = replace(assessment("maybe"), summary="неясен формат", model=model)
    return FakeScorer({"Angular, формат неясен": a})


def test_maybe_is_kept_for_the_digest_not_sent_during_the_day():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [vacancy("1"), vacancy("2", title="Angular, формат неясен")])

    report = run_once([source], state, sender, RULES, NOW, scorer=maybe_scorer())

    assert len(vacancy_messages(sender)) == 1  # only the «fit» one
    assert [m.vacancy.key for m in state.maybe] == ["habr:2"]
    assert report.source("habr").maybe == 1 and report.sent == ["habr:1"]


def test_evening_run_sends_one_digest_once_a_day():
    state, sender = bootstrapped_state("habr"), FakeSender()
    run_once([FakeSource("habr", [vacancy("2", title="Angular, формат неясен")])], state, sender, RULES, NOW,
             scorer=maybe_scorer())

    report = run_once([FakeSource("habr", [])], state, sender, RULES, EVENING, scorer=maybe_scorer())

    digest = [m for m in sender.sent if m.startswith("🤔")]
    assert len(digest) == 1 and "неясен формат" in digest[0] and "example.com/2" in digest[0]
    assert report.digest == ["habr:2"] and state.maybe == [] and state.last_digest == EVENING.date()

    state.maybe.append(Maybe(vacancy("3"), "summary", "openai/gpt-oss-120b", EVENING))
    run_once([FakeSource("habr", [])], state, sender, RULES, EVENING + timedelta(hours=2), scorer=maybe_scorer())
    assert len([m for m in sender.sent if m.startswith("🤔")]) == 1  # not twice a day


def test_yesterdays_maybe_goes_out_in_the_morning_if_the_evening_had_no_run():
    state, sender = bootstrapped_state("habr"), FakeSender()
    run_once([FakeSource("habr", [vacancy("2", title="Angular, формат неясен")])], state, sender, RULES, NOW,
             scorer=maybe_scorer())

    run_once([FakeSource("habr", [])], state, sender, RULES, NOW + timedelta(hours=20), scorer=maybe_scorer())

    assert len([m for m in sender.sent if m.startswith("🤔")]) == 1 and state.maybe == []


def test_preview_shows_the_digest_at_any_time():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [vacancy("2", title="Angular, формат неясен")])

    run_once([source], state, sender, RULES, NOW, scorer=maybe_scorer(), digest_now=True)

    assert len([m for m in sender.sent if m.startswith("🤔")]) == 1


def test_maybe_from_the_fallback_model_is_marked_and_the_reason_is_reported():
    state, sender = bootstrapped_state("habr"), FakeSender()
    scorer = maybe_scorer(model="openai/gpt-oss-20b")
    scorer.verdicts["Angular, формат неясен"].fallback_why = "gpt-oss-120b: HTTP 429, retry after 30s"
    source = FakeSource("habr", [vacancy("2", title="Angular, формат неясен")])

    report = run_once([source], state, sender, RULES, NOW, scorer=scorer, digest_now=True)

    assert "запасной модели" in [m for m in sender.sent if m.startswith("🤔")][0]
    assert report.fallbacks == [("habr:2", "gpt-oss-120b: HTTP 429, retry after 30s")]


def test_queue_is_refiltered_with_current_rules():
    state, sender = bootstrapped_state("habr"), FakeSender()
    state.pending = [Pending(vacancy("1", title="Senior Backend Engineer"), NOW),
                     Pending(vacancy("2"), NOW)]

    report = run_once([FakeSource("habr", [])], state, sender, RULES, NOW, scorer=FakeScorer())

    assert ("habr:1", "title") in report.rejected and report.sent == ["habr:2"]
