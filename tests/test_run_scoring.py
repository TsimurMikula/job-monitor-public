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
    """Verdict by (title, track) or by title; `down=True` makes every call fail like Groq being unavailable."""

    def __init__(self, verdicts=None, down=False):
        self.verdicts = verdicts or {}
        self.down = down
        self.scored, self.tracks = [], []

    def score(self, v, track="angular"):
        if self.down:
            raise ScorerUnavailable("120b: HTTP 503; 20b: HTTP 503")
        self.scored.append(v.source_id)
        self.tracks.append(track)
        found = self.verdicts.get((v.title, track)) or self.verdicts.get(v.title) or assessment("fit")
        return replace(found)


def test_scored_vacancy_is_sent_with_verdict_and_rejected_one_is_not():
    state, sender = bootstrapped_state("habr"), FakeSender()
    scorer = FakeScorer({"Angular для США": assessment("no", failed=["spoken_english"])})
    source = FakeSource("habr", [vacancy("1"), vacancy("2", title="Angular для США")])

    report = run_once([source], state, sender, RULES, NOW, scorer=scorer)

    messages = vacancy_messages(sender)
    assert len(messages) == 1 and "https://example.com/1" in messages[0] and "✅ Подходит" in messages[0]
    assert ("habr:2", "llm: spoken_english") in report.rejected
    assert state.is_seen("habr:2")
    assert report.scored == [("habr:1", "angular", "fit", "openai/gpt-oss-120b"),
                             ("habr:2", "angular", "no", "openai/gpt-oss-120b")]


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


# --- two tracks: Angular and AI ---

BOTH = "AI Fullstack-разработчик (Angular)"


def run_one(title, verdicts=None, digest_now=False):
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer(verdicts)
    report = run_once([FakeSource("habr", [vacancy("1", title=title)])], state, sender, RULES, NOW,
                      scorer=scorer, digest_now=digest_now)
    return report, scorer, vacancy_messages(sender)


def test_ai_vacancy_is_judged_by_the_ai_profile_only_and_marked():
    report, scorer, messages = run_one("Вайбкодер")

    assert scorer.tracks == ["ai"]
    assert report.sent == ["habr:1"] and "Трек: AI" in messages[0] and "Angular" not in messages[0]


def test_main_track_vacancy_is_judged_once_and_marked():
    _, scorer, messages = run_one("Angular-разработчик")

    assert scorer.tracks == ["angular"] and "Трек: Angular\n" in messages[0]


def test_unclear_vacancy_is_judged_by_both_profiles_and_the_better_verdict_wins():
    better = replace(assessment("fit"), summary="Пишем код с Claude Code")
    report, scorer, messages = run_one(BOTH, {(BOTH, "angular"): assessment("maybe"), (BOTH, "ai"): better})

    assert scorer.tracks == ["angular", "ai"]
    assert "✅ Подходит — Пишем код с Claude Code" in messages[0]
    assert "Трек: AI ✅, Angular 🤔" in messages[0]
    assert report.scored == [("habr:1", "angular", "maybe", "openai/gpt-oss-120b"),
                             ("habr:1", "ai", "fit", "openai/gpt-oss-120b")]


def test_track_that_rejected_the_vacancy_is_not_named():
    _, _, messages = run_one(BOTH, {(BOTH, "ai"): assessment("no", failed=["stack"])})

    assert "Трек: Angular\n" in messages[0]


def test_vacancy_is_rejected_only_if_every_track_rejects_it_and_the_report_says_why():
    report, _, messages = run_one(BOTH, {(BOTH, "angular"): assessment("no", failed=["stack", "level"]),
                                         (BOTH, "ai"): assessment("no", failed=["spoken_english"])})

    assert messages == []
    assert report.rejected == [("habr:1", "llm: stack,level; ai: spoken_english")]


def test_maybe_digest_names_the_track():
    _, _, messages = run_one("Вайбкодер", {"Вайбкодер": assessment("maybe")}, digest_now=True)

    assert messages[0].startswith("🤔") and "трек AI" in messages[0]


def test_each_track_counts_towards_the_budget():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer()
    source = FakeSource("habr", [vacancy("1", title=BOTH), vacancy("2")])

    run_once([source], state, sender, RULES, NOW, scorer=scorer, budget=2)

    assert scorer.scored == ["1", "1"] and [p.vacancy.key for p in state.pending] == ["habr:2"]


def test_vacancy_of_both_tracks_waits_for_a_run_with_room_for_both_calls():
    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer()
    source = FakeSource("habr", [vacancy("1"), vacancy("2", title=BOTH)], [])

    run_once([source], state, sender, RULES, NOW, scorer=scorer, budget=2)
    assert scorer.tracks == ["angular"]

    run_once([source], state, sender, RULES, NOW + timedelta(hours=4), scorer=scorer, budget=2)
    assert scorer.tracks == ["angular", "angular", "ai"] and state.pending == []


def test_unscored_digest_names_the_track():
    state, sender = bootstrapped_state("habr"), FakeSender()
    source = FakeSource("habr", [vacancy("1", title="Вайбкодер")], [], [])

    for i in range(3):
        run_once([source], state, sender, RULES, NOW + timedelta(hours=4 * i), scorer=FakeScorer(down=True))

    assert "трек AI" in vacancy_messages(sender)[0]


class SecondCallFails(FakeScorer):
    def score(self, v, track="angular"):
        if track == "ai":
            raise ScorerUnavailable("120b: HTTP 503")
        return super().score(v, track)


def test_main_track_result_is_not_lost_when_the_second_call_fails():
    state, sender = bootstrapped_state("habr"), FakeSender()

    run_once([FakeSource("habr", [vacancy("1", title=BOTH)])], state, sender, RULES, NOW, scorer=SecondCallFails())

    assert "Трек: Angular" in vacancy_messages(sender)[0] and state.pending == []


def test_vacancy_the_main_track_rejected_waits_for_the_ai_track():
    state, sender = bootstrapped_state("habr"), FakeSender()
    scorer = SecondCallFails({BOTH: assessment("no", failed=["stack"])})

    report = run_once([FakeSource("habr", [vacancy("1", title=BOTH)])], state, sender, RULES, NOW, scorer=scorer)

    assert [p.vacancy.key for p in state.pending] == ["habr:1"] and report.rejected == []
    assert any("503" in e for e in report.errors)


def test_claude_code_in_the_full_text_adds_the_ai_track():
    class WithClaude(DetailedSource):
        def details(self, v):
            return replace(v, text="Пишем код в Claude Code")

    state, sender, scorer = bootstrapped_state("habr"), FakeSender(), FakeScorer()
    run_once([WithClaude("habr", [vacancy("1", title="Fullstack-разработчик")])], state, sender, RULES, NOW,
             scorer=scorer)

    assert scorer.tracks == ["angular", "ai"]


def test_queue_gets_its_tracks_from_the_current_rules():
    state, scorer = bootstrapped_state("habr"), FakeScorer()
    state.pending = [Pending(vacancy("1", title="Вайбкодер"), NOW)]  # as loaded from state.json

    run_once([FakeSource("habr", [])], state, FakeSender(), RULES, NOW, scorer=scorer)

    assert scorer.tracks == ["ai"]


def test_without_a_scorer_the_message_still_names_the_track():
    state, sender = bootstrapped_state("habr"), FakeSender()

    run_once([FakeSource("habr", [vacancy("1", title="Вайбкодер")])], state, sender, RULES, NOW)

    assert "Трек: AI" in vacancy_messages(sender)[0]


# --- the state remembers which tracks the LLM scored (for jobbot.search, AI track) ---

def scored_tracks(state, key="habr:1"):
    return set(state.scored.get(key, {}))


def test_state_remembers_the_ai_track_with_the_links_and_company_title():
    state, scorer = bootstrapped_state("habr"), FakeScorer()
    run_once([FakeSource("habr", [vacancy("1", title="Вайбкодер")])], state, FakeSender(), RULES, NOW, scorer=scorer)

    assert scorer.tracks == ["ai"]
    assert state.scored == {"habr:1": {"ai": NOW}, "ct:acme|вайбкодер": {"ai": NOW}}


def test_state_remembers_the_angular_track_only_when_only_angular_was_scored():
    state = bootstrapped_state("habr")
    run_once([FakeSource("habr", [vacancy("1")])], state, FakeSender(), RULES, NOW, scorer=FakeScorer())

    assert scored_tracks(state) == {"angular"}


def test_state_remembers_both_tracks_even_if_one_rejected():
    state = bootstrapped_state("habr")
    scorer = FakeScorer({(BOTH, "ai"): assessment("no", failed=["stack"])})
    run_once([FakeSource("habr", [vacancy("1", title=BOTH)])], state, FakeSender(), RULES, NOW, scorer=scorer)

    assert scored_tracks(state) == {"angular", "ai"}


def test_failed_ai_call_leaves_no_ai_mark():
    state = bootstrapped_state("habr")
    run_once([FakeSource("habr", [vacancy("1", title=BOTH)])], state, FakeSender(), RULES, NOW,
             scorer=SecondCallFails())

    assert scored_tracks(state) == {"angular"}


def test_no_mark_without_a_score_prefilter_reject_queue_or_llm_down():
    state = bootstrapped_state("habr")
    source = FakeSource("habr", [vacancy("1", title="Вайбкодер"), vacancy("2", title="Вайбкодер"),
                                 vacancy("3", title="Java-разработчик")])
    run_once([source], state, FakeSender(), RULES, NOW, scorer=FakeScorer(), budget=1)  # 2 waits, 3 rejected
    assert set(state.scored) == {"habr:1", "ct:acme|вайбкодер"}
    assert [p.vacancy.key for p in state.pending] == ["habr:2"]

    state = bootstrapped_state("habr")
    for i in range(3):  # the LLM is down: the third run sends it unscored
        run_once([FakeSource("habr", [vacancy("1", title="Вайбкодер")], [], [])], state, FakeSender(), RULES,
                 NOW + timedelta(hours=4 * i), scorer=FakeScorer(down=True))
    assert state.scored == {} and state.pending == []


def test_scoring_marks_do_not_change_messages_or_llm_calls():
    plain, marked = FakeSender(), FakeSender()
    scorer_a, scorer_b = FakeScorer(), FakeScorer()
    vacancies = [vacancy("1", title="Вайбкодер"), vacancy("2"), vacancy("3", title=BOTH)]
    run_once([FakeSource("habr", vacancies)], bootstrapped_state("habr"), plain, RULES, NOW, scorer=scorer_a)
    state = bootstrapped_state("habr")
    state.scored = {"habr:1": {"ai": NOW - timedelta(days=1)}}  # marks never skip or reorder anything
    run_once([FakeSource("habr", vacancies)], state, marked, RULES, NOW, scorer=scorer_b)

    assert plain.sent == marked.sent and scorer_a.tracks == scorer_b.tracks == ["ai", "angular", "angular", "ai"]


def test_scoring_marks_are_forgotten_after_60_days_like_seen():
    state = bootstrapped_state("habr")
    state.scored = {"habr:old": {"ai": NOW - timedelta(days=61)},
                    "habr:mixed": {"angular": NOW - timedelta(days=61), "ai": NOW - timedelta(days=59)}}

    run_once([FakeSource("habr", [])], state, FakeSender(), RULES, NOW, scorer=FakeScorer())

    assert state.scored == {"habr:mixed": {"ai": NOW - timedelta(days=59)}}
