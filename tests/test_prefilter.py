from dataclasses import replace
from pathlib import Path

from jobbot.prefilter import Decision, load_rules, prefilter
from jobbot.profile import load_profile
from jobbot.vacancy import Vacancy

CONFIG = Path(__file__).parents[1] / "config"
PROFILE = load_profile(CONFIG / "profile.md")
RULES = load_rules(CONFIG / "filters.yaml", PROFILE)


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
    assert prefilter(vacancy(text="Стек: React или Angular, TypeScript"), RULES) == Decision(True)


def test_rejects_lead_and_staff_titles():
    assert prefilter(vacancy(title="Team Lead Angular"), RULES) == Decision(False, "seniority")
    assert prefilter(vacancy(title="Staff Frontend Engineer"), RULES) == Decision(False, "seniority")


def test_keeps_lead_mentioned_only_in_text():
    assert prefilter(vacancy(text="Angular. Работа в команде с тимлидом и Lead QA"), RULES) == Decision(True)


def test_rejects_seven_plus_years():
    assert prefilter(vacancy(text="Angular, опыт от 7 лет"), RULES) == Decision(False, "experience")
    assert prefilter(vacancy(text="Angular, 8+ years of experience"), RULES) == Decision(False, "experience")


def test_keeps_five_plus_years():
    assert prefilter(vacancy(text="Angular, опыт от 5 лет, 5+ years"), RULES) == Decision(True)


def test_rejects_russian_residency_and_eu_only():
    assert prefilter(vacancy(text="Angular. Только для резидентов РФ"), RULES) == Decision(False, "residency")
    assert prefilter(vacancy(text="Angular. EU only, must be based in the EU"), RULES) == Decision(False, "residency")


def test_rejects_office_outside_minsk():
    office = vacancy(title="Angular-разработчик", location="Новосибирск", remote=False)

    assert prefilter(office, RULES) == Decision(False, "office_location")


def test_keeps_minsk_office_and_unknown_format():
    assert prefilter(vacancy(location="Минск", remote=False), RULES) == Decision(True)
    assert prefilter(vacancy(location="Москва", remote=None), RULES) == Decision(True)


def test_leaves_english_requirement_to_the_llm():
    the_flex = vacancy(
        title="Product Engineer",
        text="Angular, NestJS. Daily calls with US clients, fluent English, B2+.",
    )

    assert prefilter(the_flex, RULES) == Decision(True)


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
    assert prefilter(svelte, grown) == Decision(True)
    assert prefilter(react, grown) == Decision(True)


def test_reactive_programming_is_not_react():
    assert prefilter(vacancy(text="Reactive Forms, RxJS"), RULES) == Decision(True)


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
    assert prefilter(linkedin_card("Frontend Engineer"), RULES) == Decision(True)
    assert prefilter(linkedin_card("Ведущий разработчик"), RULES) == Decision(True)
    assert prefilter(linkedin_card("Développeur Full Stack (H/F)"), RULES) == Decision(True)


def test_role_rule_does_not_apply_to_telegram_posts():
    post = replace(vacancy(title="Ищем в команду!", text="Angular, TypeScript, удалённо"), source="telegram")

    assert prefilter(post, RULES) == Decision(True)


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
