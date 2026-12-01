"""Applications the owner sent (config/applications.yaml, written by the `otklik` Claude Code skill):
a Telegram reminder when a company stays silent, and an "already applied" mark on vacancy messages."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

import yaml

from jobbot.dedup import dedup_keys
from jobbot.vacancy import Vacancy

FOLLOWUP_BUSINESS_DAYS = 6
MAX_REMINDERS = 2  # per application; then it is the owner's call
# Belarus public holidays with a fixed date. Radunitsa (moves with Easter) and working-day transfers are
# ignored: a reminder a day early or late is harmless.
HOLIDAYS = {(1, 1), (1, 2), (1, 7), (3, 8), (5, 1), (5, 9), (7, 3), (11, 7), (12, 25)}
STATUS_LABELS = {"sent": "отправлен", "replied": "ответили", "interview": "собеседование",
                 "rejected": "отказ", "closed": "закрыт"}


@dataclass
class Application:
    id: str
    date: date
    company: str
    title: str
    url: str
    channel: str  # telegram | email | form | habr | linkedin
    status: str = "sent"
    followup_at: date | None = None  # when to remind; moved forward by the skill after a follow-up letter
    mute: bool = False
    keys: list[str] = field(default_factory=list)  # dedup keys (url:*, ct:*) of the vacancy
    track: str = "angular"  # angular | ai — which profile and resume the application went with
    resume: str = ""  # what was attached: "hh: <resume title>" or "PDF <file_stem>"

    def __post_init__(self):
        if self.followup_at is None:
            self.followup_at = add_business_days(self.date, FOLLOWUP_BUSINESS_DAYS)


def add_business_days(start: date, days: int) -> date:
    day = start
    while days:
        day += timedelta(days=1)
        if day.weekday() < 5 and (day.month, day.day) not in HOLIDAYS:
            days -= 1
    return day


def load_applications(path: Path) -> list[Application]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Application(**entry) for entry in data.get("applications") or []]


# --- reminders ---

def reminder_key(a: Application) -> str:
    return f"{a.id}@{a.followup_at.isoformat()}"


def due_reminders(apps: list[Application], reminded: dict[str, datetime], today: date) -> list[Application]:
    due = []
    for a in apps:
        if a.status != "sent" or a.mute or today < a.followup_at or reminder_key(a) in reminded:
            continue
        if sum(k.startswith(a.id + "@") for k in reminded) >= MAX_REMINDERS:
            continue
        due.append(a)
    return due


def send_reminders(apps: list[Application], state, sender, now: datetime, report) -> None:
    """The mark is saved only after Telegram accepted the message: a failed send retries next run."""
    for a in due_reminders(apps, state.reminded, now.date()):
        earlier = sum(k.startswith(a.id + "@") for k in state.reminded)
        try:
            sender.send(format_reminder(a, now.date(), after_followup=earlier > 0))
        except Exception as e:
            report.errors.append(f"reminder {a.id}: {e}")
            continue
        state.reminded[reminder_key(a)] = now
        report.reminders.append(a.id)


def format_reminder(a: Application, today: date, after_followup: bool = False) -> str:
    """One follow-up letter per application (docs/apply-style.md): the second reminder offers to close it."""
    company = escape(a.company)
    action = (f"Повторное письмо уже было — скорее всего, не ответят. Закрыть: «отказ {company}»."
              if after_followup else
              f"Повторное письмо — в Claude Code: «повторное {company}». "
              f"Закрыть: «отказ {company}», не напоминать: «тихо {company}».")
    return "\n".join([
        f"⏰ Нет ответа: <b>{company}</b> — {escape(a.title)}",
        f"Отклик {a.date:%d.%m} ({escape(a.channel)}), прошло {(today - a.date).days} дн.",
        action,
        escape(a.url),
    ])


# --- "already applied" ---

def applied_index(apps: list[Application]) -> dict[str, Application]:
    """Dedup key -> application. Only link and company+title keys: text hashes differ between sources."""
    return {k: a for a in apps for k in a.keys if k.startswith(("url:", "ct:"))}


def find_applied(v: Vacancy, index: dict[str, Application] | None) -> Application | None:
    if not index:
        return None
    return next((index[k] for k in dedup_keys(v) if k in index), None)
