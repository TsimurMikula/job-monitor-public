"""One bot run: collect -> skip seen -> prefilter -> send -> remember."""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from jobbot import dedup
from jobbot.applications import find_applied
from jobbot.message import format_digest, format_maybe_digest, format_message
from jobbot.prefilter import Decision, Rules, prefilter
from jobbot.profile import ANGULAR, FILES
from jobbot.scoring import ScorerUnavailable, assess
from jobbot.state import ChannelState, Maybe, Pending, SourceState, State
from jobbot.vacancy import Vacancy

MAX_AGE = timedelta(days=7)  # a few days of downtime lose nothing
PAUSES = [timedelta(hours=12), timedelta(hours=24), timedelta(hours=72)]  # after 1st, 2nd, 3rd+ failure
EMPTY_RUNS_ALERT = 3
LLM_DOWN_RUNS = 3  # runs with the LLM unavailable before a vacancy goes out unscored
SCORE_BUDGET = 12  # LLM assessments per run (Groq free plan ~250K tokens/day, ~2K per assessment)
DIGEST_AT = time(19, 0)  # «maybe» vacancies go out once a day, in the first run after this (Minsk)


@dataclass
class SourceStats:
    """What one source gave in this run."""
    collected: int = 0  # returned by fetch
    new: int = 0  # not seen before
    passed: int = 0  # passed the prefilter (and dedup, age)
    sent: int = 0  # sent this run, including ones from the pending queue
    llm_rejected: int = 0  # rejected by the LLM this run (also from the queue)
    maybe: int = 0  # assessed «maybe» this run: kept for the daily digest
    error: str | None = None  # fetch failed
    skipped: str | None = None  # not visited this run, and why


@dataclass
class RunReport:
    sent: list[str] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    scored: list[tuple[str, str, str, str]] = field(default_factory=list)  # key, track, verdict, model
    sources: dict[str, SourceStats] = field(default_factory=dict)
    reminders: list[str] = field(default_factory=list)  # application ids reminded about
    fallbacks: list[tuple[str, str]] = field(default_factory=list)  # key, why the main model did not answer
    digest: list[str] = field(default_factory=list)  # keys sent in the «maybe» digest this run

    def source(self, name: str) -> SourceStats:
        return self.sources.setdefault(name, SourceStats())

    def mark_sent(self, v: Vacancy) -> None:
        self.sent.append(v.key)
        self.source(v.source).sent += 1


def run_once(sources, state: State, sender, rules: Rules, now: datetime,
             scorer=None, budget: int = SCORE_BUDGET, applied=None, digest_now: bool = False) -> RunReport:
    """Without a scorer, vacancies that pass the prefilter are sent unscored right away.
    `applied`: jobbot.applications.applied_index, to mark vacancies the owner already applied to.
    `digest_now`: send the «maybe» digest whatever the time (preview)."""
    report = RunReport()
    state.forget_old(now)
    _refilter_pending(state, rules, report)
    for source in sources:
        source_state = state.source(source.name)
        stats = report.source(source.name)
        if source_state.paused_until and now < source_state.paused_until:
            stats.skipped = f"пауза до {source_state.paused_until:%d.%m %H:%M}"
            continue
        if source_state.next_visit and now < source_state.next_visit:
            stats.skipped = f"не раньше {source_state.next_visit:%d.%m %H:%M}"
            continue
        if hasattr(source, "visit_gap"):  # a rare source: the next visit only after a random gap
            source_state.next_visit = now + source.visit_gap()
        try:
            vacancies = source.fetch()
        except Exception as e:
            stats.error = str(e)
            _on_failure(source.name, source_state, e, sender, now, report)
            continue
        source_state.failures, source_state.paused_until = 0, None
        stats.collected = len(vacancies)
        _track_empty(source.name, source_state, vacancies, sender, report)
        if not source_state.bootstrapped:
            for v in vacancies:
                _remember(v, state, now)
            source_state.bootstrapped = True
            continue
        for v in vacancies:
            if not state.is_seen(v.key):
                stats.new += 1
                _process(v, source, state, sender, rules, now, report, scorer, applied)
    if scorer:
        _score_pending(state, sender, scorer, budget, report, applied, now)
    _maybe_digest(state, sender, now, report, applied, digest_now)
    return report


def _refilter_pending(state: State, rules: Rules, report: RunReport) -> None:
    """The queue may hold vacancies that passed older, looser rules: drop what the current ones reject."""
    kept = []
    for p in state.pending:
        decision = prefilter(p.vacancy, rules)
        if decision.keep:
            p.tracks = decision.tracks
            kept.append(p)
        else:
            report.rejected.append((p.vacancy.key, decision.reason))
    state.pending = kept


def _on_failure(name: str, s: SourceState, error: Exception, sender, now: datetime, report: RunReport) -> None:
    s.failures += 1
    s.paused_until = now + PAUSES[min(s.failures, len(PAUSES)) - 1]
    report.errors.append(f"{name}: {error}")
    _alert(sender, f"⚠️ {name}: {error}. Пауза до {s.paused_until:%d.%m %H:%M}", report)


def _track_empty(name: str, s: SourceState, vacancies: list[Vacancy], sender, report: RunReport) -> None:
    s.empty_streak = 0 if vacancies else s.empty_streak + 1
    if s.empty_streak == EMPTY_RUNS_ALERT:
        _alert(sender, f"⚠️ {name}: {EMPTY_RUNS_ALERT} запуска подряд без вакансий — "
                       "возможно, сломался разбор или нас ограничили", report)


def _alert(sender, text: str, report: RunReport) -> None:
    try:
        sender.send(text)
    except Exception as e:
        report.errors.append(f"alert: {e}")


def _process(v: Vacancy, source, state: State, sender, rules: Rules, now: datetime, report: RunReport, scorer,
             applied) -> None:
    if v.posted_at and now - v.posted_at > MAX_AGE:
        _remember(v, state, now)
        return
    if dedup.is_duplicate(v, state.dups):
        report.rejected.append((v.key, "duplicate"))
        _remember(v, state, now)
        return
    decision = prefilter(v, rules)
    if not decision.keep:
        report.rejected.append((v.key, decision.reason))
        _remember(v, state, now)
        return
    report.source(source.name).passed += 1
    if scorer:
        full = _with_details(v, source, report)
        state.pending.append(Pending(full, now, tracks=_tracks(decision, prefilter(full, rules))))
        _remember(v, state, now)
        if stats := _channel_stats(v, state):
            stats.passed += 1
        return
    try:
        sender.send(format_message(v, applied=find_applied(v, applied), tracks=dict.fromkeys(decision.tracks, "")))
    except Exception as e:  # keep unseen: retried next run
        report.errors.append(f"send {v.key}: {e}")
        return
    report.mark_sent(v)
    _remember(v, state, now)
    if stats := _channel_stats(v, state):
        stats.passed += 1
        stats.sent += 1


def _tracks(short: Decision, full: Decision) -> tuple[str, ...]:
    """The full text may add a track («Claude Code» is seldom in the short one), but takes none away."""
    return tuple(track for track in FILES if track in short.tracks + full.tracks)


def _with_details(v: Vacancy, source, report: RunReport) -> Vacancy:
    """Full text for the LLM, where the source can give it; a refused page leaves the short text."""
    if not hasattr(source, "details"):
        return v
    try:
        return source.details(v)
    except Exception as e:
        report.errors.append(f"details {v.key}: {e}")
        return v


def _score_pending(state: State, sender, scorer, budget: int, report: RunReport, applied, now: datetime) -> None:
    """Score the queue oldest first, at most `budget` calls (two for a vacancy of both tracks).
    If the LLM is down, everything waits;
    after LLM_DOWN_RUNS such runs a vacancy is sent unscored in one digest."""
    waiting, down, calls = [], False, 0
    for p in state.pending:
        calls += len(p.tracks)
        if down or calls > budget:
            waiting.append(p)
            continue
        try:
            judged = assess(scorer, p.vacancy, p.tracks)
        except ScorerUnavailable as e:
            down = True
            report.errors.append(f"llm: {e}")
            waiting.append(p)
            continue
        for track, a in sorted(judged.items(), key=lambda item: p.tracks.index(item[0])):
            report.scored.append((p.vacancy.key, track, a.verdict, a.model))
            state.mark_scored(_scored_keys(p.vacancy), track, now)
            if a.fallback_why:
                report.fallbacks.append((p.vacancy.key, a.fallback_why))
        assessment = next(iter(judged.values()))  # the best one
        passed = {track: a.verdict for track, a in judged.items() if a.verdict != "no"}
        if not passed:
            why = [("" if track == ANGULAR else f"{track}: ") + ",".join(a.failed) for track, a in judged.items()]
            report.rejected.append((p.vacancy.key, "llm: " + "; ".join(why)))
            report.source(p.vacancy.source).llm_rejected += 1
        elif assessment.verdict == "maybe":
            state.maybe.append(Maybe(p.vacancy, assessment.summary, assessment.model, now, tuple(passed)))
            report.source(p.vacancy.source).maybe += 1
        elif _send(p.vacancy, format_message(p.vacancy, assessment, find_applied(p.vacancy, applied), passed),
                   sender, state, report):
            continue
        else:
            waiting.append(p)
    if down:
        for p in waiting:
            p.failures += 1
    overdue = [p for p in waiting if p.failures >= LLM_DOWN_RUNS]
    state.pending = [p for p in waiting if p.failures < LLM_DOWN_RUNS]
    if overdue:
        vacancies = [p.vacancy for p in overdue]
        try:
            for text in format_digest([(p.vacancy, p.tracks) for p in overdue]):
                sender.send(text)
        except Exception as e:  # try again next run
            report.errors.append(f"send digest: {e}")
            state.pending = overdue + state.pending
            return
        for v in vacancies:
            report.mark_sent(v)
            if stats := _channel_stats(v, state):
                stats.sent += 1


def _maybe_digest(state: State, sender, now: datetime, report: RunReport, applied, force: bool) -> None:
    """Once a day: the first run after DIGEST_AT, or the first run of the next day if the evening had none.
    Older than MAX_AGE is dropped (same freshness rule as for messages)."""
    state.maybe = [m for m in state.maybe if now - m.added_at <= MAX_AGE]
    if not state.maybe:
        return
    today = now.date()
    oldest_day = state.maybe[0].added_at.astimezone(now.tzinfo).date() if now.tzinfo else state.maybe[0].added_at.date()
    due = (state.last_digest is None or state.last_digest < today) and (now.time() >= DIGEST_AT or oldest_day < today)
    if not (due or force):
        return
    items = [(m.vacancy, m.summary, m.model, find_applied(m.vacancy, applied), m.tracks) for m in state.maybe]
    try:
        for text in format_maybe_digest(items):
            sender.send(text)
    except Exception as e:  # try again next run
        report.errors.append(f"send maybe digest: {e}")
        return
    for m in state.maybe:
        report.mark_sent(m.vacancy)
        report.digest.append(m.vacancy.key)
        if stats := _channel_stats(m.vacancy, state):
            stats.sent += 1
    state.maybe, state.last_digest = [], today


def _send(v: Vacancy, text: str, sender, state: State, report: RunReport) -> bool:
    try:
        sender.send(text)
    except Exception as e:
        report.errors.append(f"send {v.key}: {e}")
        return False
    report.mark_sent(v)
    if stats := _channel_stats(v, state):
        stats.sent += 1
    return True


def _scored_keys(v: Vacancy) -> list[str]:
    """What jobbot.search matches a card by: the vacancy key, its links and company + title (not the text hash)."""
    return [v.key, *(k for k in dedup.dedup_keys(v) if k.startswith(("url:", "ct:")))]


def _remember(v: Vacancy, state: State, now: datetime) -> None:
    state.mark_seen(v.key, now)
    dedup.remember(v, state.dups, now)


def _channel_stats(v: Vacancy, state: State) -> ChannelState | None:
    """Telegram vacancies are counted per channel, for the weekly registry cleanup."""
    if v.source != "telegram":
        return None
    return state.channels.setdefault(v.source_id.split("/")[0], ChannelState())
