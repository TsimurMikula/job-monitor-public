import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from jobbot.apply.check import check_application
from jobbot.apply.master import load_master, parse_master
from jobbot.apply.render import build_html, pdf_pages

FIXTURES = Path(__file__).parent / "fixtures" / "apply"
MASTER = load_master(FIXTURES / "master.yaml")
TODAY = date(2026, 10, 25)  # 4.5 years since 04.2022
VOCAB = ["Angular", "AngularJS", "React", "Vue", "NestJS", "Node.js", "Nx", "Konva", "RxJS", "NGXS", "Docker", "C#"]
STAMPS = {"ru": ["с большим интересом"], "en": ["i am excited"], "en_chars": ["—"]}
CONTACTS = {"phone": "+375 29 123-45-67", "email": "ivan@example.com"}


def cv(lang="ru", **overrides):
    """A complete CV: every fact of the master. Skills and learning come from the master, not the CV."""
    data = {
        "lang": lang, "photo": True,
        "headline": MASTER.headline[lang],
        "summary": {"ru": "Angular-разработчик, 4,5 года опыта, RxJS и NGXS.",
                    "en": "Angular developer with 4.5 years of experience, RxJS and NGXS."}[lang],
        "projects": [{"project": "p1", "bullets": [{"fact": f, "text": MASTER.facts[f][lang]}
                                                   for f in ("p1.f1", "p1.f2")]}],
    }
    return {**data, **overrides}


LETTERS = (
    "## telegram · RU\nДобрый день! Увидел вакансию Angular-разработчика. Резюме приложу файлом.\n\n"
    "## telegram · EN\nHi! I saw your Angular developer opening. CV attached.\n"
)


def folder(tmp_path, ru=None, en=None, letters=LETTERS):
    for name, data in (("cv-ru.json", ru or cv("ru")), ("cv-en.json", en or cv("en"))):
        if data != "missing":
            (tmp_path / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "letters.md").write_text(letters, encoding="utf-8")
    (tmp_path / "vacancy.txt").write_text("Пишите на hr@acme.com, +375 29 999-99-99", encoding="utf-8")
    return tmp_path


def run_check(path):
    return check_application(path, MASTER, VOCAB, STAMPS, CONTACTS, TODAY)


def errors(path):
    return [i.message for i in run_check(path) if i.level == "error"]


def warnings(path):
    return [i.message for i in run_check(path) if i.level == "warning"]


# --- check ---

def test_a_faithful_application_passes(tmp_path):
    assert run_check(folder(tmp_path)) == []


def test_unknown_fact_is_an_error(tmp_path):
    bad = cv(projects=[{"project": "p1", "bullets": [{"fact": "p1.f9", "text": "Руководил командой"}]}])
    assert any("p1.f9" in e for e in errors(folder(tmp_path, ru=bad)))


def test_number_not_in_the_fact_is_an_error(tmp_path):
    bad = cv(projects=[{"project": "p1", "bullets": [
        {"fact": "p1.f1", "text": "Перевёл сборку на Nx, время CI сократилось с 20 до 5 минут"}]}])
    assert any("5" in e and "p1.f1" in e for e in errors(folder(tmp_path, ru=bad)))


def test_inflated_experience_in_summary_is_an_error(tmp_path):
    bad = cv("en", summary="Angular developer with 6 years of experience.")
    assert any("6" in e for e in errors(folder(tmp_path, en=bad)))


def test_technology_not_in_master_is_an_error(tmp_path):
    in_bullet = cv(projects=[{"project": "p1", "bullets": [
        {"fact": "p1.f2", "text": "Сделал редактор схем на React для 3 продуктов компании"}]}])
    in_summary = cv("en", summary="Angular developer with 4.5 years of experience, Docker and RxJS.")
    found = errors(folder(tmp_path, ru=in_bullet, en=in_summary))
    assert any("React" in e for e in found) and any("Docker" in e for e in found)


def test_skill_synonym_from_any_group_is_known_but_other_technology_is_not(tmp_path):
    summary = "Angular developer with 4.5 years of experience: TS, Konva.js, RxJS and {}."
    vocab = [*VOCAB, "TS", "Konva.js"]

    def found(extra):
        path = folder(tmp_path, en=cv("en", summary=summary.format(extra)))
        return [i.message for i in check_application(path, MASTER, vocab, STAMPS, CONTACTS, TODAY)]

    assert found("NGXS") == []
    assert any("Docker" in e for e in found("Docker"))


def test_master_skill_groups_feed_skill_names_and_known_terms():
    assert MASTER.skill_names() == {"angular", "angular 17", "angular 2+", "typescript", "ts", "rxjs", "ngxs",
                                    "konva", "konva.js"}
    assert {"konva.js", "nestjs"} <= MASTER.known_terms()


def test_every_fact_of_the_master_is_in_the_cv_in_any_order(tmp_path):
    reordered = cv(projects=[{"project": "p1", "bullets": list(reversed(cv()["projects"][0]["bullets"]))}])
    assert errors(folder(tmp_path, ru=reordered)) == []

    trimmed = cv("en", projects=[{"project": "p1", "bullets": cv("en")["projects"][0]["bullets"][:1]}])
    assert any("p1.f2" in e for e in errors(folder(tmp_path, en=trimmed)))


def test_skills_in_the_cv_json_are_an_error_they_come_from_the_master(tmp_path):
    stale = cv(skills=["NestJS", "Angular"], learning=["NestJS"])
    found = errors(folder(tmp_path, ru=stale))
    assert any("skills" in e for e in found) and any("learning" in e for e in found)


def test_missing_english_version_is_an_error(tmp_path):
    no_en_letter = "## telegram · RU\nДобрый день! Резюме приложу файлом.\n"
    found = errors(folder(tmp_path, en="missing", letters=no_en_letter))
    assert any("cv-en.json" in e for e in found) and any("telegram" in e and "EN" in e for e in found)


def test_own_phone_or_email_in_a_committed_file_is_an_error(tmp_path):
    leaked = LETTERS + "\n## email · RU\nМой телефон +375291234567\n\n## email · EN\nMail me: Ivan@Example.com\n"
    found = errors(folder(tmp_path, letters=leaked))
    assert len([e for e in found if "letters.md" in e]) == 2  # vacancy.txt contacts are the company's: fine


def test_unfilled_placeholder_is_an_error_but_phone_placeholder_is_fine(tmp_path):
    letters = LETTERS.replace("Резюме приложу файлом.", "Про {company}: резюме приложу. Тел. {phone}")
    found = errors(folder(tmp_path, letters=letters))
    assert any("{company}" in e for e in found) and not any("{phone}" in e for e in found)


def test_stamps_and_long_telegram_message_are_warnings(tmp_path):
    letters = ("## telegram · RU\nС большим интересом " + "очень " * 100 + "\n\n"
               "## telegram · EN\nI am excited — truly.\n")
    found = warnings(folder(tmp_path, letters=letters))
    assert any("с большим интересом" in w for w in found)
    assert any("i am excited" in w for w in found) and any("—" in w for w in found)
    assert any("500" in w for w in found)
    assert errors(tmp_path) == []


# --- render ---

def test_html_takes_company_dates_and_role_from_master_not_from_the_cv():
    html = build_html(cv("en"), MASTER, CONTACTS, photo_uri=None)

    assert "Alfa Soft" in html and "Frontend Developer" in html and "Apr 2022" in html and "Present" in html
    assert "CI time went from 20 to 8 minutes" in html and "Diagram editor for engineers" in html
    assert "Ivan Petrov" in html and "ivan@example.com" in html and "Learning" in html and "NestJS" in html
    assert "Before IT" in html and "Process Engineer, Plant" in html


@pytest.mark.parametrize("lang, lines", [
    ("en", ["<p><b>Frontend:</b> Angular, TypeScript</p>", "<p><b>State &amp; data:</b> RxJS, NGXS</p>",
            "<p><b>Graphics:</b> Konva</p>", "<p><b>Learning:</b> NestJS</p>"]),
    ("ru", ["<p><b>Фронтенд:</b> Angular, TypeScript</p>", "<p><b>Состояние и данные:</b> RxJS, NGXS</p>",
            "<p><b>Графика:</b> Konva</p>", "<p><b>Изучаю:</b> NestJS</p>"]),
])
def test_skills_are_lines_by_group_in_the_master_order_then_learning(lang, lines):
    html = build_html(cv(lang), MASTER, CONTACTS, photo_uri=None)
    positions = [html.find(line) for line in lines]
    assert -1 not in positions and positions == sorted(positions)


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_header_has_the_stack_line_in_the_master_order_under_the_headline(lang):
    html = build_html(cv(lang), MASTER, CONTACTS, photo_uri=None)
    positions = [html.find(part) for part in (
        f'<div class="headline">{MASTER.headline[lang]}</div>',
        '<div class="stack-line">Angular · TypeScript · RxJS</div>',
        f'<div class="meta">{MASTER.location[lang]} · ')]  # the location opens the contacts line
    assert -1 not in positions and positions == sorted(positions)


def test_header_stack_must_be_master_skills(tmp_path):
    text = (FIXTURES / "master.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "master.yaml"
    bad.write_text(text.replace("header_stack: [Angular, TypeScript, RxJS]", "header_stack: [Angular, Docker]"),
                   encoding="utf-8")
    with pytest.raises(ValueError, match="Docker"):
        load_master(bad)


def test_html_in_russian_escapes_text_and_embeds_photo():
    html = build_html(cv("ru", summary="<b>Angular</b> & RxJS"), MASTER, CONTACTS, photo_uri="data:image/jpeg;base64,AAA")

    assert "Альфа Софт" in html and "04.2022" in html and "н. в." in html
    assert "&lt;b&gt;Angular&lt;/b&gt; &amp; RxJS" in html
    assert 'src="data:image/jpeg;base64,AAA"' in html


def test_contacts_are_links_to_the_right_addresses():
    contacts = {"phone": "+375 29 123-45-67", "email": "ivan@example.com", "telegram": "@ivan_dev",
                "linkedin": "linkedin.com/in/ivan-petrov"}
    html = build_html(cv("en"), MASTER, contacts, photo_uri=None)

    assert '<a href="tel:+375291234567">+375 29 123-45-67</a>' in html
    assert '<a href="mailto:ivan@example.com">ivan@example.com</a>' in html
    assert '<a href="https://t.me/ivan_dev">t.me/ivan_dev</a>' in html
    assert '<a href="https://linkedin.com/in/ivan-petrov">linkedin.com/in/ivan-petrov</a>' in html
    assert '<a href="https://github.com/example">github.com/example</a>' in html  # from the master, https:// hidden


def test_compact_layout_is_marked_on_the_body():
    assert '<body class="compact">' in build_html(cv("en"), MASTER, CONTACTS, None, compact=True)
    assert '<body class="">' in build_html(cv("en"), MASTER, CONTACTS, None)


def test_html_without_photo_when_cv_says_so():
    assert "<img" not in build_html(cv("en", photo=False), MASTER, CONTACTS, photo_uri="data:image/jpeg;base64,AAA")


@pytest.mark.parametrize("count", [1, 2, 3])
def test_pdf_page_count(count):
    pages = b"".join(b"%d 0 obj\n<< /Type /Page /Parent 2 0 R >>\nendobj\n" % (i + 3) for i in range(count))
    pdf = b"%PDF-1.4\n2 0 obj\n<< /Type /Pages /Kids [] /Count " + str(count).encode() + b" >>\nendobj\n" + pages
    assert pdf_pages(pdf) == count


# --- variants: a second CV (AI track) from the same master; the default CV must not change ---

def _ai_master():
    data = yaml.safe_load((FIXTURES / "master.yaml").read_text(encoding="utf-8"))
    data["skills"][0]["id"] = "frontend"
    data["skills"].append({"group": {"ru": "LLM", "en": "LLM"}, "id": "llm", "only": ["ai"],
                           "skills": {"Python": [], "LLM API": ["Groq"]}})
    data["projects"][0]["facts"].append({"id": "p1.f3", "only": ["ai"], "ru": "Каждый день работаю с AI-агентами",
                                         "en": "Work with AI agents every day"})
    data["own_projects"] = [{
        "id": "bot", "company": {"ru": "Бот вакансий", "en": "Job bot"},
        "role": {"ru": "Автор", "en": "Author"}, "start": "2026-10", "end": None, "link": "github.com/example/bot",
        "about": {"ru": "Бот на Python", "en": "A Python bot"}, "stack": ["Python", "Docker"],
        "facts": [{"id": "bot.f1", "ru": "Eval на 50 вакансиях", "en": "Eval on 50 vacancies"}]}]
    data["variants"] = {"ai": {
        "file_stem": "Petrov_Ivan_AI_Developer_CV",
        "headline": {"ru": "AI-разработчик", "en": "AI Developer"},
        "header_stack": ["Python", "LLM API", "Angular"],
        "sections": ["summary", "own_projects", "experience", "skills", "languages"],
        "skill_groups": ["llm", "frontend"]}}
    return parse_master(data)


AI = _ai_master()


def ai_cv(lang="ru", **overrides):
    data = {
        "lang": lang, "variant": "ai",
        "summary": {"ru": "Разработчик, 4,5 года опыта.", "en": "Developer with 4.5 years of experience."}[lang],
        "projects": [
            {"project": "bot", "bullets": [{"fact": "bot.f1", "text": AI.facts["bot.f1"][lang]}]},
            {"project": "p1", "bullets": [{"fact": f, "text": AI.facts[f][lang]} for f in ("p1.f3", "p1.f1", "p1.f2")]},
        ],
    }
    return {**data, **overrides}


def ai_errors(path):
    return [i.message for i in check_application(path, AI, VOCAB, STAMPS, CONTACTS, TODAY) if i.level == "error"]


def test_default_cv_ignores_variant_only_groups_facts_and_own_projects(tmp_path):
    html = build_html(cv("en"), AI, CONTACTS, photo_uri=None)

    assert "LLM API" not in html and "Job bot" not in html and "Personal projects" not in html
    assert html == build_html(cv("en"), MASTER, CONTACTS, photo_uri=None)
    assert ai_errors(folder(tmp_path)) == []  # p1.f3 (ai only) and bot.f1 are not required in the default CV


def test_variant_only_fact_in_the_default_cv_is_an_error(tmp_path):
    extra = cv(projects=[{"project": "p1", "bullets": [
        *cv()["projects"][0]["bullets"], {"fact": "p1.f3", "text": AI.facts["p1.f3"]["ru"]}]}])
    assert any("p1.f3" in e for e in ai_errors(folder(tmp_path, ru=extra)))


def test_own_project_in_a_cv_without_that_section_is_an_error(tmp_path):
    extra = cv(projects=[*cv()["projects"], {"project": "bot", "bullets": [{"fact": "bot.f1", "text": "Eval"}]}])
    assert any("bot" in e for e in ai_errors(folder(tmp_path, ru=extra)))


def test_variant_cv_passes_with_its_facts_and_requires_all_of_them(tmp_path):
    assert ai_errors(folder(tmp_path, ru=ai_cv("ru"), en=ai_cv("en"))) == []

    no_bot = ai_cv("en", projects=ai_cv("en")["projects"][1:])
    found = ai_errors(folder(tmp_path, ru=ai_cv("ru"), en=no_bot))
    assert any("bot.f1" in e for e in found)


def test_unknown_variant_is_an_error(tmp_path):
    assert any("hr" in e for e in ai_errors(folder(tmp_path, ru=ai_cv("ru", variant="hr"), en=ai_cv("en"))))


def test_own_project_stack_is_known_but_does_not_count_as_experience():
    assert "docker" in AI.known_terms()
    assert AI.experience_years(TODAY) == MASTER.experience_years(TODAY)


def test_variant_header_sections_and_skill_groups_come_from_the_variant():
    html = build_html(ai_cv("en"), AI, CONTACTS, photo_uri=None)

    assert '<div class="headline">AI Developer</div>' in html
    assert '<div class="stack-line">Python · LLM API · Angular</div>' in html
    order = [html.find(s) for s in ("<h2>Summary</h2>", "<h2>Personal projects</h2>", "<h2>Experience</h2>",
                                    "<h2>Skills</h2>", "<h2>Languages</h2>")]
    assert -1 not in order and order == sorted(order)
    assert "<h2>Education</h2>" not in html and "<h2>Before IT</h2>" not in html
    groups = [html.find(s) for s in ("<p><b>LLM:</b> Python, LLM API</p>", "<p><b>Frontend:</b> Angular, TypeScript</p>")]
    assert -1 not in groups and groups == sorted(groups)
    assert "State &amp; data" not in html  # not in the variant's skill_groups


def test_own_project_goes_to_its_section_with_link_and_jobs_stay_in_experience():
    html = build_html(ai_cv("ru"), AI, CONTACTS, photo_uri=None)
    own, exp = html.find("<h2>Личные проекты</h2>"), html.find("<h2>Опыт работы</h2>")

    assert -1 < own < html.find("Бот вакансий") < html.find("github.com/example/bot") < exp < html.find("Альфа Софт")
    assert "Каждый день работаю с AI-агентами" in html


def test_variant_file_stem_and_default():
    assert AI.variant("ai").file_stem == "Petrov_Ivan_AI_Developer_CV"
    assert AI.variant(None).file_stem == MASTER.file_stem == "Petrov_Ivan_Frontend_Angular_CV"


def test_variant_header_stack_and_skill_groups_must_exist():
    data = yaml.safe_load((FIXTURES / "master.yaml").read_text(encoding="utf-8"))
    data["variants"] = {"ai": {"file_stem": "X", "headline": {"ru": "X", "en": "X"}, "header_stack": ["Docker"]}}
    with pytest.raises(ValueError, match="Docker"):
        parse_master(data)
    data["variants"]["ai"] = {"file_stem": "X", "headline": {"ru": "X", "en": "X"}, "skill_groups": ["nope"]}
    with pytest.raises(ValueError, match="nope"):
        parse_master(data)
