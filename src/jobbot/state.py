"""Bot memory between runs: seen vacancies and per-source health."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from jobbot.profile import ANGULAR
from jobbot.vacancy import Vacancy

FORGET_AFTER = timedelta(days=60)
DUPLICATE_WINDOW = timedelta(days=14)


@dataclass
class SourceState:
    bootstrapped: bool = False
    failures: int = 0  # consecutive failed fetches
    paused_until: datetime | None = None
    empty_streak: int = 0  # consecutive successful fetches with zero vacancies
    next_visit: datetime | None = None  # rare sources (LinkedIn): not visited before this time
    cursor: int = 0  # LinkedIn: which search the next visit takes


@dataclass
class ChannelState:
    """One Telegram channel: when we last looked and what it gave (for the weekly registry cleanup)."""

    last_visit: datetime | None = None
    last_post_id: int | None = None  # newest post already handled
    posts: int = 0  # new posts seen
    passed: int = 0  # passed the prefilter
    sent: int = 0


@dataclass
class Pending:
    """Passed the prefilter, waits for the LLM (budget spent or LLM unavailable)."""

    vacancy: Vacancy
    added_at: datetime
    failures: int = 0  # runs in which the LLM was unavailable while this waited
    tracks: tuple[str, ...] = (ANGULAR,)  # whose profiles judge it; not saved: every run refilters the queue


@dataclass
class Maybe:
    """Assessed as «maybe»: waits for the daily digest instead of a message of its own."""

    vacancy: Vacancy
    summary: str
    model: str
    added_at: datetime
    tracks: tuple[str, ...] = (ANGULAR,)  # tracks that did not reject it


@dataclass
class State:
    seen: dict[str, datetime] = field(default_factory=dict)  # vacancy key -> first seen
    sources: dict[str, SourceState] = field(default_factory=dict)
    channels: dict[str, ChannelState] = field(default_factory=dict)  # Telegram handle -> state
    dups: dict[str, dict[str, datetime]] = field(default_factory=dict)  # dedup key -> feed -> first seen
    pending: list[Pending] = field(default_factory=list)  # oldest first
    next_run: datetime | None = None
    reminded: dict[str, datetime] = field(default_factory=dict)  # "<application id>@<followup date>" -> sent at
    maybe: list[Maybe] = field(default_factory=list)  # oldest first, for the daily digest
    last_digest: date | None = None  # day the last «maybe» digest went out (Minsk)
    # key -> track -> first scored by the LLM: the vacancy key and its url:/ct: keys (for jobbot.search, AI track).
    # Only tracks the LLM actually scored; entries older than FORGET_AFTER are dropped, like `seen`.
    scored: dict[str, dict[str, datetime]] = field(default_factory=dict)

    def is_seen(self, key: str) -> bool:
        return key in self.seen

    def mark_seen(self, key: str, when: datetime) -> None:
        self.seen.setdefault(key, when)

    def mark_scored(self, keys: list[str], track: str, when: datetime) -> None:
        for key in keys:
            self.scored.setdefault(key, {}).setdefault(track, when)

    def source(self, name: str) -> SourceState:
        return self.sources.setdefault(name, SourceState())

    def forget_old(self, now: datetime) -> None:
        self.seen = {k: t for k, t in self.seen.items() if now - t <= FORGET_AFTER}
        self.scored = {
            key: kept for key, tracks in self.scored.items()
            if (kept := {t: at for t, at in tracks.items() if now - at <= FORGET_AFTER})
        }
        self.dups = {
            key: kept for key, feeds in self.dups.items()
            if (kept := {f: t for f, t in feeds.items() if now - t <= DUPLICATE_WINDOW})
        }
