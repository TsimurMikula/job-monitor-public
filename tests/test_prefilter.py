from dataclasses import replace
from pathlib import Path

from jobbot.prefilter import Decision, load_rules, prefilter
from jobbot.profile import load_profile
from jobbot.vacancy import Vacancy

CONFIG = Path(__file__).parents[1] / "config"
PROFILE = load_profile(CONFIG / "profile.md")
RULES = load_rules(CONFIG / "filters.yaml", PROFILE)
ANGULAR_TRACK = Decision(True, tracks=("angular",))
AI_TRACK = Decision(True, tracks=("ai",))
BOTH_TRACKS = Decision(True, tracks=("angular", "ai"))


def vacancy(title="Frontend-разработчик", text="", skills=(), location=None, remote=True):
    return Vacancy(
        source="test", source_id="1", url="https://example.com/1", title=title, company="ACME",
        location=location, remote=remote, text=text, posted_at=None, skills=list(skills),
    )


def test_rejects_vacancy_outside_the_stack():
    decision = prefilter(vacancy(title="Разработчик ERP", skills=["C#", ".NETCore"]), RULES)

    assert decision.keep is False
    assert decision.reason == "stack"


def test_rejects_react_only_vacancy():
    xsolla = vacancy(title="Senior Frontend Developer", text="React, Redux, TypeScript. 5+ лет опыта.")

    assert prefilter(xsolla, RULES) == Decision(False, "framework")


def test_rejects_vue_only_vacancy():
    assert prefilter(vacancy(skills=["Vue.js", "Nuxt"]), RULES) == Decision(False, "framework")


def test_keeps_vacancy_with_react_and_angular():
    assert prefilter(vacancy(text="Стек: React или Angular, TypeScript"), RULES) == ANGULAR_TRACK


def test_rejects_lead_and_staff_titles():
    assert prefilter(vacancy(title="Team Lead Angular"), RULES) == Decision(False, "seniority")
    assert prefilter(vacancy(title="Staff Frontend Engineer"), RULES) == Decision(False, "seniority")


def test_keeps_lead_mentioned_only_in_text():
    assert prefilter(vacancy(text="Angular. Работа в команде с тимлидом и Lead QA"), RULES) == ANGULAR_TRACK


def test_rejects_seven_plus_years():
    assert prefilter(vacancy(text="Angular, опыт от 7 лет"), RULES) == Decision(False, "experience")
    assert prefilter(vacancy(text="Angular, 8+ years of experience"), RULES) == Decision(False, "experience")


def test_keeps_five_plus_years():
    assert prefilter(vacancy(text="Angular, опыт от 5 лет, 5+ years"), RULES) == ANGULAR_TRACK


def telegram_card(experience, title="AI-разработчик", about="Claude Code, TypeScript"):
    text = (f"#senior #удаленка\n\nACME\n{title}\n{experience}\nПолная занятость\n"
            f"Формат работы: удалённо\n\n{about}")
    return replace(vacancy(title=title, text=text, remote=None), source="telegram")


def test_experience_field_over_six_years_is_rejected_on_both_tracks():
    # both profiles: a minimum above 5 years does not fit
    angular = telegram_card("Опыт работы: более 6 лет", "Angular-разработчик", "Angular, RxJS")

    assert prefilter(telegram_card("Опыт работы: более 6 лет"), RULES) == Decision(False, "experience")
    assert prefilter(angular, RULES) == Decision(False, "experience")


def test_keeps_three_to_six_years_and_the_age_of_the_company():
    for experience in ["Опыт работы: 3–6 лет", "Опыт работы: 3-6 лет", "Опыт работы: 1–3 года",
                       "Опыт работы: не требуется", "Опыт работы: более 5 лет"]:
        assert prefilter(telegram_card(experience), RULES) == AI_TRACK, experience
    for about in ["Компания на рынке более 25 лет", "Компания на рынке более 6 лет",
                  "Наш опыт работы: более 6 лет на рынке", "Опыт работы компании — более 6 лет"]:
        assert prefilter(telegram_card("Опыт работы: 3–6 лет", about=about), RULES) == AI_TRACK, about


def test_rejects_russian_residency_and_eu_only():
    assert prefilter(vacancy(text="Angular. Только для резидентов РФ"), RULES) == Decision(False, "residency")
    assert prefilter(vacancy(text="Angular. EU only, must be based in the EU"), RULES) == Decision(False, "residency")


def test_rejects_office_outside_minsk():
    office = vacancy(title="Angular-разработчик", location="Новосибирск", remote=False)

    assert prefilter(office, RULES) == Decision(False, "office_location")


def test_keeps_minsk_office_and_unknown_format():
    assert prefilter(vacancy(location="Минск", remote=False), RULES) == ANGULAR_TRACK
    assert prefilter(vacancy(location="Москва", remote=None), RULES) == ANGULAR_TRACK


def test_leaves_english_requirement_to_the_llm():
    the_flex = vacancy(
        title="Product Engineer",
        text="Angular, NestJS. Daily calls with US clients, fluent English, B2+.",
    )

    assert prefilter(the_flex, RULES) == BOTH_TRACKS


def test_keeps_angular_vacancy():
    decision = prefilter(vacancy(title="Angular-разработчик", skills=["senior", "JavaScript"]), RULES)

    assert decision.keep is True
    assert decision.reason is None


def test_framework_learned_later_opens_its_vacancies():
    svelte = vacancy(title="Svelte-разработчик", text="SvelteKit, Svelte 5")
    react = vacancy(title="Frontend Developer", text="React, Redux")

    assert prefilter(svelte, RULES).keep is False
    assert prefilter(react, RULES) == Decision(False, "framework")

    grown = load_rules(CONFIG / "filters.yaml", replace(PROFILE, frameworks=["Angular", "React", "Svelte"]))
    assert prefilter(svelte, grown) == ANGULAR_TRACK
    assert prefilter(react, grown) == ANGULAR_TRACK


def test_reactive_programming_is_not_react():
    assert prefilter(vacancy(text="Reactive Forms, RxJS"), RULES) == ANGULAR_TRACK


def test_keeps_title_that_offers_senior_or_middle_besides_lead():
    assert prefilter(vacancy(title="Senior/Lead Angular Developer", text="Angular"), RULES).keep
    assert prefilter(vacancy(title="Middle+ / Team Lead фронтенд", text="Angular"), RULES).keep


def linkedin_card(title):
    note = "LinkedIn: найдено по запросу «Angular», Республика Беларусь"
    return replace(vacancy(title=title, text=note, remote=None), source="linkedin")


def test_rejects_linkedin_card_whose_title_is_not_a_developer_role():
    assert prefilter(linkedin_card("Ведущий юрисконсульт"), RULES) == Decision(False, "role")
    assert prefilter(linkedin_card("SAP Enterprise Architect"), RULES) == Decision(False, "role")


def test_keeps_linkedin_card_for_a_developer_role_without_angular_in_the_title():
    assert prefilter(linkedin_card("Frontend Engineer"), RULES) == ANGULAR_TRACK
    assert prefilter(linkedin_card("Ведущий разработчик"), RULES) == ANGULAR_TRACK
    assert prefilter(linkedin_card("Développeur Full Stack (H/F)"), RULES) == ANGULAR_TRACK


def test_role_rule_does_not_apply_to_telegram_posts():
    post = replace(vacancy(title="Ищем в команду!", text="Angular, TypeScript, удалённо"), source="telegram")

    assert prefilter(post, RULES) == ANGULAR_TRACK


# --- another role in the title (26.10: backend, SRE, intern, C# came as «maybe») ---

def test_another_role_in_the_title_is_rejected():
    for title in ["Senior Backend Engineer", "Backend Developer (TypeScript / Node.js / NestJS)",
                  "Site Reliability Engineer Internship", "Développeur C# (H/F)", "Senior .NET-разработчик",
                  "Middle Automation QA Engineer (JS/TS)", "Go Developer", "Вакансия 1С-разработчик"]:
        assert prefilter(vacancy(title=title, text="Angular"), RULES) == Decision(False, "title"), title


def test_title_with_frontend_fullstack_or_angular_goes_to_the_llm():
    for title in ["Fullstack Developer (Java/Angular)", "Frontend-разработчик (Angular, .NET)",
                  "Ведущий фронтенд (frontend) разработчик/программист (JS, PHP, web)", "Angular Developer (Python)"]:
        assert prefilter(vacancy(title=title, text="Angular"), RULES).keep, title


def test_title_words_match_whole_words_only():
    for title in ["Senior JavaScript Developer", "International Angular Engineer", "Google Angular Engineer",
                  "HTML/CSS верстальщик на Angular"]:
        assert prefilter(vacancy(title=title, text="Angular"), RULES).keep, title


def test_telegram_first_line_counts_as_a_title_only_if_it_reads_like_a_role():
    post = replace(vacancy(title="Backend, Frontend, QA — подборка недели", text="Angular"), source="telegram")
    assert prefilter(post, RULES).keep
    role = replace(post, title="Python-разработчик")
    assert prefilter(role, RULES) == Decision(False, "title")


# --- the AI track (config/filters.yaml, section `ai`): a vacancy passes if it fits at least one track ---

def test_vibe_coder_goes_to_the_ai_track_only():
    for title in ["Product Builder (вйбкодер)", "Маг-вайбкодер (Vibe Coding Shaman)", "Вейбкодер для платформы",
                  "Harness Engineer / ИИ-инженер", "Автоматизатор на Claude Code"]:
        assert prefilter(vacancy(title=title, text="TypeScript, Node.js"), RULES) == AI_TRACK, title


def test_ai_name_with_frontend_or_angular_is_unclear_and_goes_to_both_tracks():
    angular_stack = vacancy(title="AI Product Engineer", text="Стек: Angular, NestJS")
    frontend_title = vacancy(title="Frontend-разработчик (вайбкодинг)", text="TypeScript")

    assert prefilter(angular_stack, RULES) == BOTH_TRACKS
    assert prefilter(frontend_title, RULES) == BOTH_TRACKS


def test_ai_in_the_title_counts_only_next_to_a_developer_role():
    for title in ["AI-разработчик (автоматизация)", "Python-разработчик (по работе с ИИ-агентами)",
                  "Ведущий разработчик (AI-проекты)", "AI Automation Engineer", "AI-native разработчик",
                  "Senior Full Stack Developer, LLM", "IT-специалист / Web-разработчик со знанием нейросетей",
                  "Специалист по автоматизации бизнес-процессов (ИИ-технологии)"]:
        assert "ai" in prefilter(vacancy(title=title, text="FastAPI"), RULES).tracks, title
    for title in ["AI-тренер", "Маркетолог (ИИ-инструменты)", "Разметчик данных для AI", "Email developer"]:
        assert not prefilter(vacancy(title=title, text="FastAPI"), RULES).keep, title


def test_claude_code_in_the_text_opens_an_ordinary_developer_vacancy():
    react = vacancy(title="Fullstack-разработчик (React)", text="React. Ежедневно используем Claude Code, вайбкодим")
    plain = vacancy(title="Fullstack-разработчик", text="TypeScript, AI-first команда")
    angular = vacancy(title="Angular-разработчик", text="Плюсом будет Claude Code")
    copilot = vacancy(title="Fullstack-разработчик (React)", text="React. Плюсом будет Cursor или Copilot")
    office = vacancy(title="Менеджер проектов", text="Вайбкодинг приветствуется")

    assert prefilter(react, RULES) == AI_TRACK
    assert prefilter(plain, RULES) == BOTH_TRACKS
    assert prefilter(angular, RULES) == ANGULAR_TRACK  # clearly the main track: no second LLM call
    assert prefilter(copilot, RULES) == Decision(False, "framework")
    assert prefilter(office, RULES) == Decision(False, "stack")


def test_telegram_post_may_name_the_role_below_the_first_line():
    post = replace(vacancy(title="Привет! Ищем человека в команду",
                           text="Привет! Ищем человека в команду\n\nНужен разработчик. Пишем код в Claude Code."),
                   source="telegram")
    course = replace(post, title="Курс по вайбкодингу",
                     text="Научим вайбкодить за месяц. " + "Отзывы учеников. " * 30 + "Учим и разработчиков")

    assert prefilter(post, RULES) == AI_TRACK
    assert not prefilter(course, RULES).keep


def test_ai_track_rejects_other_roles_and_languages_in_the_title():
    for title in ["ML/AI инженер", "AI-first Java разработчик", "AI QA Engineer", "Android Developer (AI-first)",
                  "AI Data Engineer", "SEO-специалист (вайбкодер)", "AI-программист / специалист клиентской поддержки",
                  "Стажёр AI-разработчик", "Student Engineer (AI)", "DevSecOps Engineer — AI-Native продукты", "AI Computer Vision Engineer"]:
        assert not prefilter(vacancy(title=title, text="Claude Code"), RULES).keep, title
    for title in ["Claude Code Backend Developer", "Python-разработчик (ИИ-агенты)", "AI Engineer (HTML, LLM)"]:
        assert prefilter(vacancy(title=title, text=""), RULES) == AI_TRACK, title


def test_common_limits_hold_for_the_ai_track_too():
    ai = vacancy(title="AI-разработчик", text="Claude Code")

    assert prefilter(replace(ai, title="Lead AI Engineer"), RULES) == Decision(False, "seniority")
    assert prefilter(replace(ai, text="Опыт от 7 лет"), RULES) == Decision(False, "experience")
    assert prefilter(replace(ai, text="Только граждане России, гражданство РФ"), RULES) == Decision(False, "residency")
    assert prefilter(replace(ai, location="Брест", remote=False), RULES) == Decision(False, "office_location")
    assert prefilter(replace(ai, location="Минск", remote=False), RULES) == AI_TRACK


def test_ai_role_that_is_not_mine_still_goes_to_the_main_track_if_it_fits():
    # the main track must lose nothing: its own rules alone decide for it
    fullstack = vacancy(title="Fullstack Developer (Java/Angular), AI", text="Angular")

    assert prefilter(fullstack, RULES) == ANGULAR_TRACK
