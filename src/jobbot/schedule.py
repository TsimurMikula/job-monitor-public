"""Human-like run schedule: random 2–4 h gaps (4–6 h on weekends), daytime only, Minsk time."""

from datetime import datetime, time, timedelta, timezone

MINSK = timezone(timedelta(hours=3))  # Belarus has no DST
LAST_RUN = time(23, 0)
MORNING_START = time(8, 30)  # no run starts before it or after LAST_RUN (except --force)
MORNING_SPREAD_MIN = 120  # first run of the day: 08:30–10:30


def next_run_at(after: datetime, rng) -> datetime:
    after = after.astimezone(MINSK)
    weekend = after.weekday() >= 5
    gap = rng.uniform(4, 6) if weekend else rng.uniform(2, 4)
    candidate = after + timedelta(hours=gap)
    if MORNING_START <= candidate.time() <= LAST_RUN:
        return candidate.replace(second=0, microsecond=0)
    day = candidate.date() + timedelta(days=candidate.time() > LAST_RUN)  # past midnight: this same morning
    morning = datetime.combine(day, MORNING_START, MINSK)
    return morning + timedelta(minutes=round(rng.uniform(0, MORNING_SPREAD_MIN)))


def is_due(now: datetime, next_run: datetime | None) -> bool:
    """Never at night, even if the saved time has come (an old state, or GitHub started the run hours late)."""
    if not MORNING_START <= now.astimezone(MINSK).time() <= LAST_RUN:
        return False
    return next_run is None or now >= next_run
