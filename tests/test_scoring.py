import json

import pytest

from jobbot.scoring import InvalidAnswer, parse_assessment

TEXT = """Ищем Senior Angular-разработчика в продуктовую команду.
Стек: Angular 17, RxJS, NgRx. Опыт от 3 лет.
Полная удалёнка, можно из Беларуси.
Английский на уровне чтения документации."""


def answer(**overrides):
    data = {
        "is_vacancy": {"answer": "yes", "quote": "Ищем Senior Angular-разработчика"},
        "stack": {"answer": "yes", "quote": "Стек: Angular 17, RxJS, NgRx"},
        "level": {"answer": "yes", "quote": "Опыт от 3 лет"},
        "location": {"answer": "yes", "quote": "Полная удалёнка, можно из Беларуси"},
        "spoken_english": {"answer": "no", "quote": "Английский на уровне чтения документации"},
        "summary": "Angular-продукт на удалёнке, английский только для чтения.",
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def test_all_criteria_met_is_a_fit_with_quotes_kept():
    a = parse_assessment(answer(), TEXT, model="openai/gpt-oss-120b")

    assert a.verdict == "fit"
    assert a.answers["stack"].quote == "Стек: Angular 17, RxJS, NgRx"
    assert a.summary == "Angular-продукт на удалёнке, английский только для чтения."
    assert a.model == "openai/gpt-oss-120b"


def test_spoken_english_requirement_rejects_the_vacancy():
    text = TEXT + "\nЕженедельные созвоны с заказчиком из США на английском."
    a = parse_assessment(
        answer(spoken_english={"answer": "yes", "quote": "созвоны с заказчиком из США на английском"}),
        text, model="m",
    )

    assert a.verdict == "no"
    assert a.failed == ["spoken_english"]


def test_wrong_stack_or_location_rejects_the_vacancy():
    text = TEXT + "\nОсновной фронтенд на React. Только офис в Москве."
    a = parse_assessment(
        answer(stack={"answer": "no", "quote": "фронтенд на React"}, location={"answer": "no", "quote": "Только офис в Москве"}),
        text, model="m",
    )

    assert a.verdict == "no"
    assert a.failed == ["stack", "location"]


def test_unknown_answer_makes_it_a_maybe():
    a = parse_assessment(answer(location={"answer": "unknown", "quote": ""}), TEXT, model="m")

    assert a.verdict == "maybe"
    assert a.unknown == ["location"]


def test_quote_matches_despite_case_and_line_breaks():
    a = parse_assessment(answer(stack={"answer": "yes", "quote": "angular 17, rxjs,   ngrx. опыт"}), TEXT, model="m")

    assert a.answers["stack"].quote == "angular 17, rxjs,   ngrx. опыт"


def test_invented_quote_is_dropped():
    a = parse_assessment(answer(stack={"answer": "yes", "quote": "Angular 18 и Signals"}), TEXT, model="m")

    assert a.answers["stack"].quote == ""
    assert a.verdict == "fit"


def test_rejection_without_a_real_quote_becomes_unknown():
    a = parse_assessment(
        answer(spoken_english={"answer": "yes", "quote": "Upper-Intermediate English for daily calls"}), TEXT, model="m",
    )

    assert a.verdict == "maybe"
    assert a.unknown == ["spoken_english"]


@pytest.mark.parametrize("raw", [
    "not json",
    "[]",
    json.dumps({"summary": "no answers"}),
    answer(stack={"answer": "maybe", "quote": ""}),
    answer(level="yes"),
    answer(summary=42),
], ids=["not-json", "list", "no-answers", "bad-value", "flat-answer", "bad-summary"])
def test_reply_outside_the_schema_is_invalid(raw):
    with pytest.raises(InvalidAnswer):
        parse_assessment(raw, TEXT, model="m")


def test_ad_or_digest_instead_of_a_vacancy_is_rejected_even_without_a_quote():
    a = parse_assessment(answer(is_vacancy={"answer": "no", "quote": ""}), TEXT, model="m")

    assert a.verdict == "no"
    assert a.failed == ["is_vacancy"]


def test_city_alone_does_not_reject_location():
    text = TEXT + "\nLocation: Москва"
    a = parse_assessment(answer(location={"answer": "no", "quote": "Location: Москва"}), text, model="m")

    assert a.verdict == "maybe"
    assert a.answers["location"].value == "unknown"


def test_office_in_another_city_still_rejects_location():
    text = TEXT + "\nФормат работы: офис (Москва)"
    a = parse_assessment(answer(location={"answer": "no", "quote": "офис (Москва)"}), text, model="m")

    assert a.failed == ["location"]


def test_english_level_below_b2_alone_is_not_spoken_english():
    text = TEXT + "\nАнглийский B1+, свободный русский"
    a = parse_assessment(answer(spoken_english={"answer": "yes", "quote": "Английский B1+"}), text, model="m")

    assert a.verdict == "maybe"
    assert a.answers["spoken_english"].value == "unknown"


def test_english_b2_still_counts_as_spoken():
    text = TEXT + "\nEnglish level: B2 (Upper-Intermediate) or higher."
    a = parse_assessment(answer(spoken_english={"answer": "yes", "quote": "English level: B2"}), text, model="m")

    assert a.failed == ["spoken_english"]


def test_country_alone_still_rejects_location():
    text = TEXT + "\nЛокация: РФ"
    a = parse_assessment(answer(location={"answer": "no", "quote": "Локация: РФ"}), text, model="m")

    assert a.failed == ["location"]


def test_fluent_russian_is_not_spoken_english():
    text = TEXT + "\nАнглийский B1+, свободный русский"
    a = parse_assessment(
        answer(spoken_english={"answer": "yes", "quote": "Английский B1+, свободный русский"}), text, model="m")

    assert a.answers["spoken_english"].value == "unknown"


def test_fluent_english_still_counts_as_spoken():
    text = TEXT + "\nСвободный английский."
    a = parse_assessment(answer(spoken_english={"answer": "yes", "quote": "Свободный английский"}), text, model="m")

    assert a.failed == ["spoken_english"]


def test_remote_alone_does_not_reject_location():
    a = parse_assessment(answer(location={"answer": "no", "quote": "Полная удалёнка"}), TEXT, model="m")

    assert a.answers["location"].value == "unknown"


def test_one_to_three_years_does_not_reject_level():
    text = TEXT + "\nExperience: От 1 года до 3 лет"
    a = parse_assessment(answer(level={"answer": "no", "quote": "От 1 года до 3 лет"}), text, model="m")

    assert a.answers["level"].value == "unknown"


def test_junior_or_long_experience_still_rejects_level():
    text = TEXT + "\nJunior Frontend. Опыт от 8 лет."
    junior = parse_assessment(answer(level={"answer": "no", "quote": "Junior Frontend"}), text, model="m")
    eight = parse_assessment(answer(level={"answer": "no", "quote": "Опыт от 8 лет"}), text, model="m")

    assert junior.failed == ["level"] and eight.failed == ["level"]


def test_stack_rejection_must_name_another_technology():
    text = TEXT + "\nAI-разработчик (fullstack, Claude Code / Cursor). Фронтенд на React."
    vague = parse_assessment(answer(stack={"answer": "no", "quote": "fullstack, Claude Code / Cursor"}), text, model="m")
    react = parse_assessment(answer(stack={"answer": "no", "quote": "Фронтенд на React"}), text, model="m")

    assert vague.answers["stack"].value == "unknown"
    assert react.failed == ["stack"]


def test_russian_junior_title_still_rejects_level():
    text = TEXT + "\nМладший программист 1С"
    a = parse_assessment(answer(level={"answer": "no", "quote": "Младший программист 1С"}), text, model="m")

    assert a.failed == ["level"]


def test_office_or_remote_choice_does_not_reject_location():
    text = TEXT + "\nПолный рабочий день - Офис + удаленная"
    a = parse_assessment(answer(location={"answer": "no", "quote": "Офис + удаленная"}), text, model="m")

    assert a.answers["location"].value == "unknown"


def test_remote_only_from_russia_still_rejects_location():
    text = TEXT + "\nУдалённо, только из РФ"
    a = parse_assessment(answer(location={"answer": "no", "quote": "Удалённо, только из РФ"}), text, model="m")

    assert a.failed == ["location"]


def test_office_in_minsk_never_rejects_location():
    text = TEXT + "\nФормат работы: офис в Минске"
    a = parse_assessment(answer(location={"answer": "no", "quote": "офис в Минске"}), text, model="m")

    assert a.answers["location"].value == "unknown"


# --- quotes: typography and «…» (26.10) ---

def test_quote_with_typographic_quotes_and_ellipsis_is_kept():
    text = TEXT + "\nФормат — «удалённо, но только для резидентов РФ»."
    a = parse_assessment(
        answer(location={"answer": "no", "quote": "Формат - удаленно … только для резидентов РФ"}),
        text, model="m",
    )

    assert a.verdict == "no" and a.failed == ["location"]


def test_ellipsis_pieces_must_each_be_in_the_text():
    a = parse_assessment(
        answer(location={"answer": "no", "quote": "Полная удалёнка … только для резидентов РФ"}),
        TEXT, model="m",
    )

    assert a.answers["location"].value == "unknown" and a.answers["location"].quote == ""


def test_csharp_and_years_plus_still_reject_after_normalization():
    text = TEXT + "\nБэкенд на C#. Опыт 7+ лет."
    a = parse_assessment(
        answer(stack={"answer": "no", "quote": "Бэкенд на C#."}, level={"answer": "no", "quote": "«Опыт 7+ лет»"}),
        text, model="m",
    )

    assert a.failed == ["stack", "level"]


# --- the AI track: its own reasons to reject (config/ai-profile.md) ---

def ai_verdict(quote, question="stack"):
    a = parse_assessment(answer(**{question: {"answer": "no", "quote": quote}}), TEXT + "\n" + quote,
                         model="m", track="ai")
    return a.verdict


@pytest.mark.parametrize("quote", [
    "Коммерческий Python от 1 года", "Backend на FastAPI", "Фронтенд на React и Vue 3", "Интеграция данных и API",
    "Любой backend-язык",
])
def test_ai_track_does_not_reject_python_backend_or_react(quote):
    assert ai_verdict(quote) == "maybe"

@pytest.mark.parametrize("quote", [
    "Опыт fine-tuning LLM (LoRA/PEFT, SFT)", "Обучение моделей на PyTorch", "C# / .NET - обязательно!",
    "Обслуживать GPU-серверы", "Специалист клиентской поддержки", "Cursor будет плюсом", "Разработка на Yii2 и PHP",
])
def test_ai_track_rejects_ml_infrastructure_other_languages_and_ai_as_a_mere_plus(quote):
    assert ai_verdict(quote) == "no"


def test_ai_track_level_leaves_juniors_and_no_experience_to_the_owner_but_rejects_internships():
    assert ai_verdict("Junior, можно без опыта", "level") == "maybe"
    assert ai_verdict("Оплачиваемая стажировка", "level") == "no"
    assert ai_verdict("Опыт от 6 лет", "level") == "no"


@pytest.mark.parametrize("quote", ["Remote (Germany)", "Удалённо (только Польша)", "удалёнка (Сербия)", "Remote - Cyprus",
                                   "релокейт, офис"])
def test_ai_track_rejects_remote_work_tied_to_another_country_and_relocation(quote):
    assert ai_verdict(quote, "location") == "no"


@pytest.mark.parametrize("quote", ["удалённо (Казань)", "Remote (Belarus, Poland)", "Удалённо (Беларусь, Польша)",
                                   "Remote. Company: Acme, Germany", "Berlin, Germany", "Remote (Worldwide)"])
def test_ai_track_does_not_reject_a_city_an_address_or_a_list_with_belarus(quote):
    assert ai_verdict(quote, "location") == "maybe"


def test_rejection_the_code_did_not_accept_is_kept_for_diagnosis():
    invented = answer(location={"answer": "no", "quote": "переезд на Кипр"},
                      stack={"answer": "no", "quote": "Опыт от 3 лет"})

    a = parse_assessment(invented, TEXT, model="m")

    assert a.verdict == "maybe"
    assert a.dropped == {"stack": "Опыт от 3 лет", "location": "переезд на Кипр"}
    assert parse_assessment(answer(), TEXT, model="m").dropped == {}


# --- the AI track: a reordered quote and a «yes» that contradicts its own quote ---

def location(text, value, quote, track="ai"):
    return parse_assessment(answer(location={"answer": value, "quote": quote}), TEXT + "\n" + text, "m", track)


def test_ai_track_accepts_a_rejection_whose_quote_only_reorders_one_line():
    a = location("Инженер, г. Белград, Сербия, релокейт, офис, фуллтайм", "no", "релокейт, офис, г. Белград, Сербия")

    assert a.failed == ["location"] and a.dropped == {}


@pytest.mark.parametrize("text, quote", [
    ("Без релокации.\nОфис есть", "офис, релокации"),  # pieces of different lines
    ("Помогаем, релокейта нет, офис уютный", "офис уютный, релокейт"),  # a part of a word
    ("г. Минск, релокейт не нужен, офис", "офис, г. Минск"),  # an office in Minsk fits
    ("г. Белград, фуллтайм", "фуллтайм, г. Белград"),  # names no reason
    ("г. Белград, офис", "офис, релокейт"),  # an invented piece
])
def test_ai_track_does_not_build_a_rejection_out_of_unrelated_pieces(text, quote):
    assert location(text, "no", quote).verdict == "maybe"


def test_main_track_still_needs_the_quote_word_for_word():
    line = "Инженер, г. Белград, Сербия, релокейт, офис"

    assert location(line, "no", "релокейт, офис, г. Белград", track="angular").verdict == "maybe"


@pytest.mark.parametrize("quote", ["Remote (United Kingdom)", "Location: 🌍 Remote (Germany)", "удалённо (только Польша)",
                                   "Remote (Spain, Portugal)", "Remote (USA only)"])
def test_ai_track_yes_with_remote_work_only_from_other_countries_is_a_rejection(quote):
    a = location(quote, "yes", quote)

    # TEXT itself allows Belarus, so the vacancy is judged on its own line here
    own = parse_assessment(answer(location={"answer": "yes", "quote": quote}), quote, "m", "ai")
    assert a.verdict == "fit"
    assert own.failed == ["location"] and own.forced == ["location"]


@pytest.mark.parametrize("text, quote", [
    ("удалённо (Казань)", "удалённо (Казань)"),
    ("Remote (Poland, Belarus)", "Remote (Poland, Belarus)"),
    ("Remote (Germany). Можно и из Беларуси", "Remote (Germany)"),
    ("Remote (Germany) или удалённо из любой точки мира", "Remote (Germany)"),
    ("Remote (Germany, worldwide)", "Remote (Germany, worldwide)"),
    ("Remote (Germany-based company)", "Remote (Germany-based company)"),
    ("Remote (Russia)", "Remote (Russia)"),
    ("Remote. Acme, Germany", "Remote. Acme, Germany"),
])
def test_ai_track_keeps_yes_for_a_city_an_address_belarus_anywhere_and_russia(text, quote):
    a = parse_assessment(answer(location={"answer": "yes", "quote": quote}), text, "m", "ai")

    assert a.answers["location"].value == "yes" and a.forced == []


def test_main_track_yes_is_never_overruled():
    quote = "Remote (United Kingdom)"
    a = parse_assessment(answer(location={"answer": "yes", "quote": quote}), quote, "m")

    assert a.answers["location"].value == "yes" and a.forced == []
