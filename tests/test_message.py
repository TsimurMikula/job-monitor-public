from jobbot.message import TELEGRAM_LIMIT, format_message
from jobbot.vacancy import Vacancy


def vacancy(**overrides):
    fields = dict(
        source="habr", source_id="1000168612", url="https://career.habr.com/vacancies/1000168612",
        title="Angular-разработчик", company="Top Selection", location=None, remote=True,
        text="", posted_at=None, skills=["senior", "JavaScript"],
    )
    return Vacancy(**{**fields, **overrides})


def test_message_shows_the_essentials_and_marks_missing_llm_score():
    message = format_message(vacancy())

    assert message == (
        "<b>Angular-разработчик</b> — Top Selection\n"
        "Удалённо · habr\n"
        "senior, JavaScript\n"
        "⚠️ без оценки нейросети\n"
        "https://career.habr.com/vacancies/1000168612"
    )


def test_message_escapes_html_from_vacancy_data():
    message = format_message(vacancy(title="<script> & C++_dev", company="A&B <Ltd>"))

    assert "<b>&lt;script&gt; &amp; C++_dev</b> — A&amp;B &lt;Ltd&gt;" in message


def test_message_fits_telegram_limit_and_keeps_the_link():
    message = format_message(vacancy(skills=["x" * 100] * 100))

    assert len(message) <= TELEGRAM_LIMIT
    assert message.endswith("https://career.habr.com/vacancies/1000168612")


def assessment(verdict="fit", **answers):
    from jobbot.scoring import Answer, Assessment
    base = {
        "stack": Answer("yes", "Angular 17 <standalone>"),
        "level": Answer("yes", "Senior"),
        "location": Answer("yes", "удалёнка из РБ"),
        "spoken_english": Answer("no", "English: reading docs"),
    }
    base.update(answers)
    unknown = [q for q, a in base.items() if a.value == "unknown"]
    return Assessment(verdict, base, "Продуктовая команда & AI.", "openai/gpt-oss-120b", [], unknown)


def test_message_with_llm_score_shows_verdict_reasons_and_quotes():
    message = format_message(vacancy(), assessment())

    assert message == (
        "<b>Angular-разработчик</b> — Top Selection\n"
        "Удалённо · habr\n"
        "senior, JavaScript\n"
        "✅ Подходит — Продуктовая команда &amp; AI.\n"
        "✔ Стек: «Angular 17 &lt;standalone&gt;»\n"
        "✔ Грейд: «Senior»\n"
        "✔ Формат: «удалёнка из РБ»\n"
        "✔ Разговорный английский не нужен: «English: reading docs»\n"
        "https://career.habr.com/vacancies/1000168612"
    )


def test_maybe_message_says_what_is_unclear():
    from jobbot.scoring import Answer
    message = format_message(vacancy(), assessment("maybe", location=Answer("unknown", "")))

    assert "🤔 Возможно — Продуктовая команда &amp; AI." in message
    assert "? Формат: неясно" in message
