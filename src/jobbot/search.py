"""Helper for the `poisk` Claude Code skill (vacancy search in the owner's Chrome): what is already known,
the freshness window, and the search memory `search/seen.yaml`. Keys are built by the bot's own
`dedup_keys`, so a vacancy the bot saw, the owner applied to, or an earlier search found is skipped.

  python -m jobbot.search since                  freshness window since the last search (<= 7 days)
  python -m jobbot.search check <cards.json>     NEW / KNOWN for each card [{url, company, title, track}]
  python -m jobbot.search remember <cards.json>  add cards (+ verdict, other fields) to seen.yaml, set last_run
  python -m jobbot.search text <url>             saved vacancy text for this link (exit 1 if none)
  python -m jobbot.search board [--days 21]      every ✅/🤔 of the last N days as Markdown, by category

  --dir search/rabota (before the command): separate memory for the `rabota` skill (default: search).

Two tracks (skill poisk): Angular — `verdict` (config/profile.md), AI — `verdict_ai` (config/ai-profile.md).
A card with `"track": "ai"` or `"both"` is checked only against what was judged for the AI track: applications,
searches with `verdict_ai`, and what the bot's LLM scored by the AI profile (`scored` in the bot's state, by the
vacancy's link or company + title, kept 60 days like `seen`). The bot's `seen`/`dups` and searches without
`verdict_ai` do not count for AI: the bot saw those vacancies, or judged them for Angular only. Bot states saved
before 02.12.2026 have no `scored`, so nothing the bot judged before then counts for AI.
"""

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from jobbot.applications import load_applications
from jobbot.dedup import CANONICAL, dedup_keys
from jobbot.profile import AI
from jobbot.vacancy import Vacancy

ROOT = Path(__file__).resolve().parents[2]
SEARCH = ROOT / "search"
MAX_AGE = timedelta(days=7)  # the bot's rule: older vacancies are not shown
MARGIN = timedelta(hours=2)  # a run takes up to ~2 h: overlap instead of a gap, dups are skipped anyway
FORGET = timedelta(days=60)  # like the bot's seen
BOT_KEYS = {"habr", "linkedin"}  # url:<name>:<id> -> the bot's own seen key <name>:<id>
OWN_IDS = [  # sites the bot does not read: id from the link
    ("telegram", re.compile(r"(?<![\w.])t(?:elegram)?\.me/(?:s/)?(\w+)/(\d+)")),
    ("getmatch", re.compile(r"getmatch\.ru/vacancies/(\d+)")),
]


def card_keys(url: str, company: str | None, title: str) -> list[str]:
    """Every key the vacancy may be known by: links and company+title (bot's dups), bot's seen key, own id."""
    keys = [k for k in dedup_keys(Vacancy("search", "", url, title, company or None, None, None, "", None))
            if k.startswith(("url:", "ct:"))]
    for k in list(keys):
        name, _, vid = k.removeprefix("url:").partition(":")
        if k.startswith("url:") and name in BOT_KEYS:
            keys.append(f"{name}:{vid}")
    for name, pattern in OWN_IDS:
        if m := pattern.search(url):
            keys.append(f"{name}:{'/'.join(m.groups())}")
    return list(dict.fromkeys(keys))


def card_id(url: str) -> str:
    """One stable id per link: `hh:123`, `linkedin:456`, `getmatch:7`…; unknown sites — a hash of the link."""
    for name, pattern in [*CANONICAL, *OWN_IDS]:
        if m := pattern.search(url):
            return f"{name}:{'/'.join(m.groups())}"
    return "url:" + hashlib.sha1(url.split("#")[0].rstrip("/").encode()).hexdigest()[:12]


def text_path(url: str, base: Path | None = None) -> Path:
    return (base or SEARCH) / "texts" / (re.sub(r"[:/]", "-", card_id(url)) + ".txt")


# --- what is known ---

def load_seen(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    data = data or {}
    return {"last_run": data.get("last_run"), "vacancies": data.get("vacancies") or {}}


def known_index(seen: dict, applications: list, bot_state: dict | None, track: str | None = None) -> dict[str, str]:
    """key -> where it is known from (shown to the owner). `track="ai"`: only what was judged for the AI track —
    applications, searches with `verdict_ai`, and what the bot's LLM scored by the AI profile (`scored`)."""
    index: dict[str, str] = {}
    if track == "ai":
        for key, tracks in (bot_state or {}).get("scored", {}).items():
            if AI in tracks:
                index.setdefault(key, "бот, AI")
        bot_state = None
    for key in (bot_state or {}).get("seen", {}):
        index.setdefault(key, "бот")
    for key in (bot_state or {}).get("dups", {}):
        if key.startswith(("url:", "ct:")):
            index.setdefault(key, "бот")
    for a in applications:
        for key in [*a.keys, *card_keys(a.url, a.company, a.title)]:
            index.setdefault(key, f"отклик {a.date}")
    for vid, entry in seen["vacancies"].items():
        if track == "ai" and "verdict_ai" not in entry:
            continue
        verdict = entry.get("verdict_ai" if track == "ai" else "verdict", "")
        where = f"поиск {entry.get('date')} {verdict}".rstrip()
        for key in [vid, *card_keys(entry.get("url", ""), entry.get("company"), entry.get("title", ""))]:
            index.setdefault(key, where)
    return index


def known(card: dict, index: dict[str, str]) -> str | None:
    return next((index[k] for k in card_keys(card["url"], card.get("company"), card.get("title", ""))
                 if k in index), None)


def bot_state(root: Path = ROOT) -> dict | None:
    """The bot's state from the `state` branch (`git fetch origin state` first); None if unavailable."""
    try:
        out = subprocess.run(["git", "show", "origin/state:state.json"], cwd=root, capture_output=True,
                             check=True, encoding="utf-8").stdout
        return json.loads(out)
    except (subprocess.CalledProcessError, OSError, ValueError):
        return None


# --- freshness and memory ---

def window(last_run: datetime | None, now: datetime) -> datetime:
    since = now - MAX_AGE
    return max(since, last_run - MARGIN) if last_run else since


def remember(seen: dict, cards: list[dict], now: datetime) -> dict:
    today = now.date()
    vacancies = {k: v for k, v in seen["vacancies"].items()
                 if today - _as_date(v.get("date", today)) <= FORGET}
    for c in cards:
        vid = card_id(c["url"])
        old = vacancies.get(vid, {})
        vacancies[vid] = {
            **old,  # the other track's verdict and reason stay
            "date": old.get("date", today.isoformat()),  # first seen: the board's 🆕 and age
            "verdict": c.get("verdict", old.get("verdict", "skip")), "title": c.get("title", ""),
            "company": c.get("company") or "", "url": c["url"],
            **{k: v for k, v in c.items() if k not in RESERVED and v not in (None, "")},
        }
    return {"last_run": now.isoformat(timespec="seconds"), "vacancies": vacancies}


# --- the board: everything suitable, not only what is new ---

RESERVED = {"date", "verdict", "title", "company", "url"}
CATEGORIES = ["склад", "охрана", "офис", "выкладка", "удалёнка", "подработка"]  # rabota.by report order
COLUMNS = [("site", "Площадка"), ("net", "На руки"), ("schedule", "График"), ("place", "Место"),
           ("reason", "Причина"), ("quote", "Цитата")]


def board(seen: dict, today: date, days: int = 21, top: int = 5) -> str:
    """✅/🤔 seen in the last `days` days: top-N overall, then by category; ✅ first, then by `net_min` (net
    income floor, BYN), unknown last. 🆕 — first seen on the last run's day."""
    last = _as_date(seen["last_run"]) if seen["last_run"] else today
    rows = [v for v in seen["vacancies"].values()
            if v.get("verdict") in ("✅", "🤔") and today - _as_date(v.get("date", today)) <= timedelta(days=days)]
    rank = lambda v: (v["verdict"] != "✅", -(v.get("net_min") or -1))  # noqa: E731
    head = "| | Вакансия | Компания | " + " | ".join(t for _, t in COLUMNS) + " |\n|" + "---|" * (3 + len(COLUMNS))

    def line(v: dict) -> str:
        new = " 🆕" if _as_date(v.get("date", today)) >= last else ""
        cells = [str(v.get(k, "")).replace("|", "/") for k, _ in COLUMNS]
        cells[-1] = f"«{cells[-1]}»" if cells[-1] else ""  # the quote
        return f"| {v['verdict']}{new} | [{v['title']}]({v['url']}) | {v['company']} | " + " | ".join(cells) + " |"

    out = [f"## Топ-{top} сейчас", head, *map(line, sorted(rows, key=rank)[:top])]
    cats = CATEGORIES + sorted({v.get("category", "другое") for v in rows} - set(CATEGORIES))
    for cat in cats:
        group = sorted((v for v in rows if v.get("category", "другое") == cat), key=rank)
        if group:
            out += ["", f"## {cat.capitalize()} ({len(group)})", head, *map(line, group)]
    return "\n".join(out) + "\n"


def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


# --- CLI ---

def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m jobbot.search", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", default="search",
                        help="memory folder: search (skill poisk) or search/rabota (skill rabota)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("since")
    sub.add_parser("check").add_argument("cards", type=Path)
    sub.add_parser("remember").add_argument("cards", type=Path)
    sub.add_parser("text").add_argument("url")
    sub.add_parser("board").add_argument("--days", type=int, default=21)
    args = parser.parse_args()
    global SEARCH
    SEARCH = ROOT / args.dir
    {"since": _since, "check": _check, "remember": _remember, "text": _text, "board": _board}[args.command](args)


def _since(args) -> None:
    now = datetime.now().astimezone()
    last = load_seen(SEARCH / "seen.yaml")["last_run"]
    last = datetime.fromisoformat(str(last)) if last else None
    since = window(last, now)
    hours = math.ceil((now - since).total_seconds() / 3600)
    print(f"last_run: {last.isoformat(timespec='minutes') if last else 'нет (первый запуск)'}")
    print(f"since: {since.isoformat(timespec='minutes')}")
    print(f"hours: {hours}\ndays: {math.ceil(hours / 24)}\nlinkedin_f_TPR: r{hours * 3600}")


def _check(args) -> None:
    cards = json.loads(args.cards.read_text(encoding="utf-8"))
    state = bot_state()
    if state is None:
        print("WARNING: нет origin/state:state.json (git fetch origin state) — дубли бота не проверены")
    seen, apps = load_seen(SEARCH / "seen.yaml"), load_applications(ROOT / "config" / "applications.yaml")
    index, ai_index = known_index(seen, apps, state), known_index(seen, apps, state, track="ai")
    new = 0
    for c in cards:
        where = known(c, index)
        note = where
        if c.get("track") in ("ai", "both"):
            where = known(c, ai_index)
            note = where or (f"{note} — только Angular" if note else None)
        new += where is None
        print(f"{'NEW  ' if where is None else 'KNOWN'} {c['url']}  {c.get('company') or ''} — {c.get('title', '')}"
              + (f"  [{note}]" if note else ""))
    print(f"new={new} known={len(cards) - new}")


def _remember(args) -> None:
    cards = json.loads(args.cards.read_text(encoding="utf-8"))
    path = SEARCH / "seen.yaml"
    seen = remember(load_seen(path), cards, datetime.now().astimezone())
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "# Память поиска вакансий (скиллы poisk, rabota): что уже показано/отсеяно (ключ — id ссылки). Пишет jobbot.search.\n"
    path.write_text(head + yaml.safe_dump(seen, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    print(f"{path}: {len(seen['vacancies'])} записей, last_run {seen['last_run']}")
    for c in cards:
        best = min((v for v in (c.get("verdict"), c.get("verdict_ai")) if v in ("✅", "🤔")), default=None)
        if best:
            p = text_path(c["url"])
            print(f"{best} {c['url']} -> {p.relative_to(ROOT)}{'' if p.exists() else '  (НЕТ ТЕКСТА)'}")


def _board(args) -> None:
    print(board(load_seen(SEARCH / "seen.yaml"), datetime.now().astimezone().date(), args.days), end="")


def _text(args) -> None:
    p = text_path(args.url)
    if not p.exists():
        sys.exit(f"нет {p.relative_to(ROOT)}")
    print(p)


if __name__ == "__main__":
    main()
