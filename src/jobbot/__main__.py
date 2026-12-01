"""Entry point: python -m jobbot [--dry-run] [--force]."""

import argparse
import json
import os
import random
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import requests
import yaml

from jobbot.applications import applied_index, load_applications, send_reminders
from jobbot.http import PoliteSession
from jobbot.prefilter import load_rules
from jobbot.profile import ANGULAR, load_profiles
from jobbot.run import SourceStats, run_once
from jobbot.schedule import MINSK, is_due, next_run_at
from jobbot.scoring import GroqScorer
from jobbot.sources.habr import HabrSource
from jobbot.sources.himalayas import HimalayasSource
from jobbot.sources.linkedin import LinkedInSource
from jobbot.sources.telegram import TelegramSource
from jobbot.state import ChannelState
from jobbot.state_store import load_state, save_state
from jobbot.telegram_bot import PrintSender, TelegramSender

ROOT = Path(__file__).resolve().parents[2]
START_JITTER_SECONDS = 300


def build_sources(config: dict, state) -> list:
    sources = []
    habr = config.get("habr", {})
    if habr.get("enabled"):
        sources.append(HabrSource(habr["queries"], PoliteSession(pause=tuple(habr["pause_seconds"]))))
    telegram = config.get("telegram", {})
    if telegram.get("enabled"):
        sources.append(TelegramSource(
            load_channels(ROOT / telegram["registry"]), state,
            PoliteSession(pause=tuple(telegram["pause_seconds"])),
            limit=telegram["max_channels_per_run"], now=lambda: datetime.now(MINSK),
        ))
    linkedin = config.get("linkedin", {})
    if linkedin.get("enabled"):
        sources.append(LinkedInSource(
            linkedin["searches"], state, PoliteSession(pause=tuple(linkedin["pause_seconds"])),
            gap_hours=tuple(linkedin["visit_gap_hours"]),
        ))
    himalayas = config.get("himalayas", {})
    if himalayas.get("enabled"):
        sources.append(HimalayasSource(
            himalayas["queries"], PoliteSession(pause=tuple(himalayas["pause_seconds"])), country=himalayas["country"],
        ))
    return sources


def build_scorer(profiles) -> GroqScorer | None:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        print("GROQ_API_KEY is not set: vacancies are sent without LLM score")
        return None
    return GroqScorer(key, profiles, http=requests.Session(), sleep=time.sleep)


def load_channels(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["channels"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, default=Path("state/state.json"))
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--dry-run", action="store_true", help="print messages, do not save state")
    parser.add_argument("--force", action="store_true", help="ignore schedule (also at night) and start jitter")
    parser.add_argument("--ping", action="store_true", help="send one test message and exit")
    args = parser.parse_args()

    if args.ping:
        TelegramSender(os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]).send(
            "✅ job-monitor-bot подключён. Новые вакансии будут приходить сюда."
        )
        print("Ping sent")
        return

    now = datetime.now(MINSK)
    state = load_state(args.state)
    if not args.force and not is_due(now, state.next_run):
        print(f"Not due now: next run at {state.next_run}, and only 08:30-23:00 Minsk")
        return

    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    dry_run = args.dry_run
    if not dry_run and not (token and chat_id):
        print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are not set: skipping (use --dry-run to preview)")
        return
    config = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    if dry_run:
        print("DRY RUN: messages are printed, state is not saved")
        sender = PrintSender()
        for name in config:  # preview what a normal run would send
            state.source(name).bootstrapped = True
            state.source(name).next_visit = None  # a rare source is visited in every preview
        for ch in load_channels(ROOT / "config" / "telegram_channels.yaml"):  # treat every post as new
            state.channels.setdefault(ch["handle"], ChannelState(last_post_id=0))
    else:
        sender = TelegramSender(token, chat_id)
    if not args.force:
        time.sleep(random.uniform(0, START_JITTER_SECONDS))
        if not is_due(datetime.now(MINSK), state.next_run):  # the pause went past 23:00: wait for the morning
            print("Not due any more after the start pause")
            return

    profiles = load_profiles(ROOT / "config")
    rules = load_rules(ROOT / "config" / "filters.yaml", profiles[ANGULAR])
    applications = load_applications(ROOT / "config" / "applications.yaml")
    report = run_once(build_sources(config, state), state, sender, rules, datetime.now(MINSK),
                      scorer=build_scorer(profiles), applied=applied_index(applications), digest_now=dry_run)
    send_reminders(applications, state, sender, datetime.now(MINSK), report)
    state.next_run = next_run_at(datetime.now(MINSK), random)

    if not dry_run:
        save_state(state, args.state)
    queued = Counter(p.vacancy.source for p in state.pending)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(
        json.dumps({**asdict(report), "pending": [p.vacancy.key for p in state.pending],
                    "maybe": [m.vacancy.key for m in state.maybe],
                    "pending_by_source": dict(queued),
                    "next_run": state.next_run.isoformat(), "dry_run": dry_run},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    llm_rejected = [(key, why) for key, why in report.rejected if why.startswith("llm:")]
    for key, track, verdict, model in report.scored:
        print(f"LLM {track:7} {verdict:5} {model.split('/')[-1]:13} {key}")
    for key, why in llm_rejected:
        print(f"LLM rejected {key}: {why}")
    for key, why in report.fallbacks:
        print(f"LLM fallback {key}: {why}")
    for name in sorted(report.sources.keys() | queued.keys()):
        s = report.sources.get(name) or SourceStats()
        status = f" error={s.error}" if s.error else f" skipped: {s.skipped}" if s.skipped else ""
        print(f"source {name:10} collected={s.collected} new={s.new} passed={s.passed} "
              f"sent={s.sent} maybe={s.maybe} llm_rejected={s.llm_rejected} pending={queued[name]}{status}")
    print(f"sent={len(report.sent)} rejected={len(report.rejected)} (llm: {len(llm_rejected)}) "
          f"pending={len(state.pending)} maybe_waiting={len(state.maybe)} digest={len(report.digest)} "
          f"reminders={report.reminders} errors={report.errors} "
          f"next_run={state.next_run:%d.%m %H:%M}")


if __name__ == "__main__":
    main()
