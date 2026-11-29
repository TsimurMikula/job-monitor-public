"""Telegram message text (parse_mode=HTML)."""

from html import escape

from jobbot.applications import STATUS_LABELS
from jobbot.scoring import Assessment
from jobbot.vacancy import Vacancy

TELEGRAM_LIMIT = 4096
NO_SCORE = "⚠️ без оценки нейросети"
VERDICTS = {"fit": "✅ Подходит", "maybe": "🤔 Возможно"}
LABELS = {"is_vacancy": "Это вакансия", "stack": "Стек", "level": "Грейд", "location": "Формат",
          "spoken_english": "Разговорный английский"}
GOOD_LABELS = {**LABELS, "spoken_english": "Разговорный английский не нужен"}
QUOTE_LIMIT = 150


def format_message(vacancy: Vacancy, assessment: Assessment | None = None, applied=None) -> str:
    """`applied`: the owner's earlier application to this vacancy (jobbot.applications.Application)."""
    header = f"<b>{escape(vacancy.title[:200])}</b>"
    if vacancy.company:
        header += f" — {escape(vacancy.company[:100])}"
    if applied:
        status = STATUS_LABELS.get(applied.status, applied.status)
        header += f"\n🔁 Уже откликался {applied.date:%d.%m}, статус: {escape(status)}"
    where = [escape(vacancy.location[:100])] if vacancy.location else []
    if vacancy.remote is True:
        where.append("Удалённо")
    elif vacancy.remote is False:
        where.append("Офис/гибрид")
    where.append(vacancy.source)
    skills = escape(", ".join(vacancy.skills)[:400])
    link = escape(vacancy.url)
    score = _score_lines(assessment) if assessment else [NO_SCORE]

    lines = [header, " · ".join(where), skills, *score, link]
    message = "\n".join(line for line in lines if line)
    if len(message) > TELEGRAM_LIMIT:  # last resort: drop the skills line
        message = "\n".join(line for line in [header, " · ".join(where), *score, link] if line)
    return message


def _score_lines(a: Assessment) -> list[str]:
    lines = [f"{VERDICTS.get(a.verdict, a.verdict)} — {escape(a.summary[:300])}"]
    for q, answer in a.answers.items():
        if q == "is_vacancy" and answer.value != "unknown":
            continue  # obvious for a vacancy that was sent
        if answer.value == "unknown":
            lines.append(f"? {LABELS[q]}: неясно")
        elif answer.quote:
            lines.append(f"✔ {GOOD_LABELS[q]}: «{escape(answer.quote[:QUOTE_LIMIT])}»")
        else:
            lines.append(f"✔ {GOOD_LABELS[q]}")
    return lines


def format_digest(vacancies: list[Vacancy]) -> list[str]:
    """Vacancies the LLM could not assess for several runs: one or more messages, each ≤ TELEGRAM_LIMIT."""
    head = f"{NO_SCORE}: нейросеть недоступна, вакансии прошли только фильтр"
    return _pack(head, [f"{_title_line(v)}\n{escape(v.url)}" for v in vacancies])


def format_maybe_digest(items: list[tuple]) -> list[str]:
    """The day's «maybe» vacancies in one digest. Item: (vacancy, LLM summary, model, the owner's earlier
    application to it — jobbot.applications.Application — or None)."""
    head = f"{VERDICTS['maybe']} — за день: {len(items)}. Нейросеть не уверена, посмотри по ссылкам"
    lines = []
    for v, summary, model, applied in items:
        notes = [escape(summary[:200])]
        if applied:
            status = STATUS_LABELS.get(applied.status, applied.status)
            notes.append(f"🔁 уже откликался {applied.date:%d.%m}, {escape(status)}")
        if model.endswith("20b"):
            notes.append("оценка запасной модели")
        lines.append(f"{_title_line(v)}\n{' · '.join(notes)}\n{escape(v.url)}")
    return _pack(head, lines)


def _title_line(v: Vacancy) -> str:
    return f"<b>{escape(v.title[:200])}</b>" + (f" — {escape(v.company[:100])}" if v.company else "")


def _pack(head: str, items: list[str]) -> list[str]:
    """Items under one heading, split into messages of at most TELEGRAM_LIMIT."""
    messages, current = [], head
    for item in items:
        if len(current) + 2 + len(item) > TELEGRAM_LIMIT:
            messages.append(current)
            current = head
        current += "\n\n" + item
    messages.append(current)
    return messages
