"""Checks of an application folder before the owner sends it.
Errors: the CV says something the master CV does not (fact, number, technology), a language version is
missing, the owner's contacts leak into files that go to git, a placeholder is left, the PDF is too long.
Warnings: template phrases and over-long letters."""

import json
import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from jobbot.apply.master import Master, Variant
from jobbot.apply.render import MAX_PAGES, pdf_pages

LANGS = ("ru", "en")
LETTER_LIMITS = {"telegram": 500, "email": 1200}
ALLOWED_PLACEHOLDERS = {"phone", "email"}  # filled in by hand when sending
SECTION = re.compile(r"^## (\w+) · (RU|EN)\s*$", re.M)
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?")


@dataclass
class Issue:
    level: str  # error | warning
    message: str


def check_application(folder: Path, master: Master, vocab: list[str], stamps: dict, contacts: dict,
                      today: date, sent: bool = False) -> list[Issue]:
    """`sent`: the folder records what the company already got, so facts added to the master later may be
    missing; everything the CV does say is still checked."""
    issues: list[Issue] = []
    for lang in LANGS:
        path = folder / f"cv-{lang}.json"
        if not path.exists():
            issues.append(Issue("error", f"нет {path.name}"))
            continue
        cv = json.loads(path.read_text(encoding="utf-8"))
        issues += _check_cv(path.name, cv, master, vocab, stamps, today, sent)
    letters = folder / "letters.md"
    if letters.exists():
        issues += _check_letters(letters.read_text(encoding="utf-8"), stamps)
    else:
        issues.append(Issue("error", "нет letters.md"))
    issues += _check_contacts(folder, contacts)
    for pdf in sorted(folder.glob("*.pdf")):
        if (pages := pdf_pages(pdf.read_bytes())) > MAX_PAGES:
            issues.append(Issue("error", f"{pdf.name}: {pages} стр., нужно не больше {MAX_PAGES}"))
    return issues


# --- CV ---

def _check_cv(name: str, cv: dict, master: Master, vocab: list[str], stamps: dict, today: date,
              sent: bool) -> list[Issue]:
    issues = []
    lang = cv.get("lang")
    if lang not in LANGS:
        return [Issue("error", f"{name}: lang должен быть ru или en")]
    skill_names = master.skill_names()
    learning = {t.lower() for t in master.learning}
    strip = sorted(skill_names | learning, key=len, reverse=True)  # "Angular 17" is not a claim about 17

    for field in ("skills", "learning"):
        if field in cv:
            issues.append(Issue("error", f"{name}: убери {field} — навыки и «изучаю» рендер берёт из мастера, "
                                         "в его порядке"))

    try:
        variant = master.variant(cv.get("variant"))
    except KeyError:
        return [*issues, Issue("error", f"{name}: варианта {cv.get('variant')} нет в мастере (variants)")]
    known, required = master.known_terms(variant), master.required_facts(variant)

    # Every fact of the variant goes into the CV; the vacancy only decides their order.
    used = {fact_id for block in cv.get("projects", []) for b in block.get("bullets", []) for fact_id in _fact_ids(b)}
    for fact_id in required:
        if fact_id not in used and not sent:
            issues.append(Issue("error", f"{name}: пропущен факт {fact_id} — в резюме идут все факты мастера"))

    years = master.experience_years(today)
    facts = [master.facts[fact_id] for fact_id in required]
    all_fact_numbers = set().union(*(_numbers(f["ru"] + " " + f["en"], strip) for f in facts))
    allowed_summary = all_fact_numbers | {_num(math.floor(years)), _num(math.floor(years * 2) / 2)}
    for field in ("headline", "summary"):
        text = cv.get(field, "")
        if extra := _numbers(text, strip) - allowed_summary:
            issues.append(Issue("error", f"{name}: {field}: числа {sorted(extra)} не следуют из мастера "
                                         f"(стаж {years:.1f} г.)"))
        if unknown := {t for t in _terms(text, vocab) if t.lower() not in known}:
            issues.append(Issue("error", f"{name}: {field}: {sorted(unknown)} нет в мастере"))
        issues += _stamps(f"{name}: {field}", text, lang, stamps)

    for block in cv.get("projects", []):
        project_id = block.get("project")
        if not (project := master.project(project_id)):
            issues.append(Issue("error", f"{name}: проекта {project_id} нет в мастере"))
            continue
        section = "own_projects" if master.is_own(project_id) else "experience"
        if section not in variant.sections:
            issues.append(Issue("error", f"{name}: проект {project_id} — раздела {section} нет в этом варианте"))
            continue
        if not variant.shows(project):
            issues.append(Issue("error", f"{name}: проект {project_id} — только для вариантов {project['only']}"))
            continue
        for bullet in block.get("bullets", []):
            fact_ids, text = _fact_ids(bullet), bullet.get("text", "")
            if bad := _unusable_facts(fact_ids, master, variant, project_id):
                issues += [Issue("error", f"{name}: {message}") for message in bad]
                continue
            where = " + ".join(fact_ids)
            source = " ".join(master.facts[f]["ru"] + " " + master.facts[f]["en"] for f in fact_ids)
            if extra := _numbers(text, strip) - _numbers(source, strip):
                issues.append(Issue("error", f"{name}: пункт {where}: чисел {sorted(extra)} нет в факте"))
            in_fact = {t.lower() for t in _terms(source, vocab)}
            if unknown := {t for t in _terms(text, vocab) if t.lower() not in known | in_fact}:
                issues.append(Issue("error", f"{name}: пункт {where}: {sorted(unknown)} нет ни в факте, ни в мастере"))
    return issues


def _fact_ids(bullet: dict) -> list[str]:
    """A bullet tells one fact ("p1.f1") or joins several related ones (["p1.f3", "p1.f5"])."""
    fact = bullet.get("fact")
    return fact if isinstance(fact, list) and fact else [fact]


def _unusable_facts(fact_ids: list[str], master: Master, variant: Variant, project_id: str) -> list[str]:
    bad = []
    for fact_id in fact_ids:
        fact = master.facts.get(fact_id)
        if not fact or fact["project"] != project_id:
            bad.append(f"факта {fact_id} нет в проекте {project_id}")
        elif not variant.shows(fact):
            bad.append(f"факт {fact_id} — только для вариантов {fact['only']}")
    return bad


def _numbers(text: str, strip: list[str]) -> set[str]:
    for term in strip:
        text = re.sub(_term_pattern(term), " ", text, flags=re.I)
    return {_num(float(n.replace(",", "."))) for n in NUMBER.findall(text)}


def _num(n: float) -> str:
    return f"{n:g}"


def _terms(text: str, vocab: list[str]) -> set[str]:
    """Technologies from the vocabulary mentioned in the text, spelled as in the vocabulary."""
    return {t for t in vocab if re.search(_term_pattern(t), text, flags=re.I)}


def _term_pattern(term: str) -> str:
    return r"(?<![\w.#+])" + re.escape(term) + r"(?![\w#+])"


# --- letters ---

def _check_letters(text: str, stamps: dict) -> list[Issue]:
    issues, found = [], {}
    parts = SECTION.split(text)  # [preamble, channel, LANG, body, channel, LANG, body, ...]
    for channel, lang, body in zip(parts[1::3], parts[2::3], parts[3::3]):
        body = body.strip()
        found.setdefault(channel, set()).add(lang)
        where = f"letters.md: {channel} · {lang}"
        if (limit := LETTER_LIMITS.get(channel)) and len(body) > limit:
            issues.append(Issue("warning", f"{where}: {len(body)} символов, лучше до {limit}"))
        issues += _stamps(where, body, lang.lower(), stamps)
        for placeholder in sorted(set(re.findall(r"\{(\w+)\}", body)) - ALLOWED_PLACEHOLDERS):
            issues.append(Issue("error", f"{where}: не заполнено {{{placeholder}}}"))
    if not found:
        issues.append(Issue("error", "letters.md: нет разделов «## <способ> · RU/EN»"))
    for channel, langs in found.items():
        for lang in {"RU", "EN"} - langs:
            issues.append(Issue("error", f"letters.md: {channel} — нет {lang}"))
    return issues


def _stamps(where: str, text: str, lang: str, stamps: dict) -> list[Issue]:
    low = text.lower()
    hits = [s for s in stamps.get(lang, []) if s in low]
    if lang == "en":
        hits += [c for c in stamps.get("en_chars", []) if c in text]
    return [Issue("warning", f"{where}: штамп «{s}»") for s in hits]


# --- contacts ---

def _check_contacts(folder: Path, contacts: dict) -> list[Issue]:
    """The owner's phone and email live only in contacts.local.yaml and the PDFs; vacancy.txt holds the
    company's contacts and is not checked."""
    phone = re.sub(r"\D", "", contacts.get("phone") or "")[-9:]
    email = (contacts.get("email") or "").lower()
    issues = []
    for path in sorted([*folder.glob("*.md"), *folder.glob("*.json")]):
        text = path.read_text(encoding="utf-8")
        if len(phone) == 9 and phone in re.sub(r"\D", "", text):
            issues.append(Issue("error", f"{path.name}: твой телефон — замени на {{phone}}"))
        if email and email in text.lower():
            issues.append(Issue("error", f"{path.name}: твоя почта — замени на {{email}}"))
    return issues
