"""State <-> JSON file (the file lives on the `state` branch)."""

import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from jobbot.profile import ANGULAR
from jobbot.state import ChannelState, Maybe, Pending, SourceState, State
from jobbot.vacancy import Vacancy


def load_state(path: Path) -> State:
    if not path.exists():
        return State()
    data = json.loads(path.read_text(encoding="utf-8"))
    return State(
        seen={k: datetime.fromisoformat(v) for k, v in data.get("seen", {}).items()},
        sources={
            name: SourceState(
                bootstrapped=s["bootstrapped"], failures=s["failures"], empty_streak=s["empty_streak"],
                paused_until=_dt(s.get("paused_until")), next_visit=_dt(s.get("next_visit")),
                cursor=s.get("cursor", 0),
            )
            for name, s in data.get("sources", {}).items()
        },
        channels={
            handle: ChannelState(**{**c, "last_visit": _dt(c.get("last_visit"))})
            for handle, c in data.get("channels", {}).items()
        },
        dups={
            key: {feed: datetime.fromisoformat(t) for feed, t in feeds.items()}
            for key, feeds in data.get("dups", {}).items()
        },
        pending=[
            Pending(_vacancy(p["vacancy"]),
                    datetime.fromisoformat(p["added_at"]), p["failures"])
            for p in data.get("pending", [])
        ],
        next_run=_dt(data.get("next_run")),
        reminded={k: datetime.fromisoformat(v) for k, v in data.get("reminded", {}).items()},
        maybe=[
            Maybe(_vacancy(m["vacancy"]), m["summary"], m["model"], datetime.fromisoformat(m["added_at"]),
                  tuple(m.get("tracks", [ANGULAR])))
            for m in data.get("maybe", [])
        ],
        last_digest=date.fromisoformat(data["last_digest"]) if data.get("last_digest") else None,
        scored={  # absent in files saved before 02.12.2026
            key: {track: datetime.fromisoformat(t) for track, t in tracks.items()}
            for key, tracks in data.get("scored", {}).items()
        },
    )


def save_state(state: State, path: Path) -> None:
    data = {
        "next_run": _iso(state.next_run),
        "sources": {
            name: {**asdict(s), "paused_until": _iso(s.paused_until), "next_visit": _iso(s.next_visit)} for name, s in sorted(state.sources.items())
        },
        "channels": {
            handle: {**asdict(c), "last_visit": _iso(c.last_visit)} for handle, c in sorted(state.channels.items())
        },
        "dups": {key: {f: t.isoformat() for f, t in sorted(feeds.items())} for key, feeds in sorted(state.dups.items())},
        "pending": [
            {"vacancy": _vacancy_dict(p.vacancy),
             "added_at": p.added_at.isoformat(), "failures": p.failures}
            for p in state.pending
        ],
        "reminded": {k: v.isoformat() for k, v in sorted(state.reminded.items())},
        "maybe": [
            {"vacancy": _vacancy_dict(m.vacancy), "summary": m.summary, "model": m.model,
             "added_at": m.added_at.isoformat(), "tracks": list(m.tracks)}
            for m in state.maybe
        ],
        "last_digest": state.last_digest.isoformat() if state.last_digest else None,
        "scored": {key: {t: at.isoformat() for t, at in sorted(tracks.items())}
                   for key, tracks in sorted(state.scored.items())},
        "seen": {k: v.isoformat() for k, v in sorted(state.seen.items())},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _vacancy(d: dict) -> Vacancy:
    return Vacancy(**{**d, "posted_at": _dt(d["posted_at"])})


def _vacancy_dict(v: Vacancy) -> dict:
    return {**asdict(v), "posted_at": _iso(v.posted_at)}


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
