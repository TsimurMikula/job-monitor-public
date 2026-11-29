"""Cheap rule-based filter: drops only clearly unsuitable vacancies before the LLM."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from jobbot.profile import Profile
from jobbot.vacancy import Vacancy


@dataclass(frozen=True)
class Rules:
    stack_any: re.Pattern
    mine: re.Pattern  # frontend frameworks from the profile
    others: re.Pattern | None  # other frontend frameworks
    seniority_title: re.Pattern
    seniority_also: re.Pattern  # another grade in the same title: keep
    experience: re.Pattern
    residency: re.Pattern
    home_cities: re.Pattern
    role_title: re.Pattern | None = None  # a developer role in the title (only for role_sources)
    role_sources: frozenset[str] = frozenset()
    title_reject: re.Pattern | None = None  # clearly another role in the title
    title_keep: re.Pattern | None = None  # ...unless the title also names frontend/fullstack/a profile framework


@dataclass(frozen=True)
class Decision:
    keep: bool
    reason: str | None = None


def load_rules(path: Path, profile: Profile) -> Rules:
    """Rules from config/filters.yaml; the stack comes from the candidate profile."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    mine = {name.casefold() for name in profile.frameworks}
    others = [name for name in data["other_frameworks"] if name.casefold() not in mine]
    return Rules(
        stack_any=_any_of(data["stack_any"] + [term(n) for n in profile.frameworks + profile.backend]),
        mine=_any_of([term(n) for n in profile.frameworks]),
        others=_any_of([term(n) for n in others]) if others else None,
        seniority_title=_any_of(data["seniority_title"]),
        seniority_also=_any_of(data["seniority_also"]),
        experience=_any_of(data["experience"]),
        residency=_any_of(data["residency"]),
        home_cities=_any_of(data["home_cities"]),
        role_title=_any_of(data["role_title"]) if data.get("role_title") else None,
        role_sources=frozenset(data.get("role_sources", [])),
        title_reject=_any_of(data["title_reject"]) if data.get("title_reject") else None,
        title_keep=_any_of(data.get("title_keep", []) + [term(n) for n in profile.frameworks]),
    )


def prefilter(vacancy: Vacancy, rules: Rules) -> Decision:
    haystack = " ".join([vacancy.title, vacancy.text, *vacancy.skills])
    if (vacancy.source in rules.role_sources and rules.role_title
            and not rules.role_title.search(vacancy.title) and not rules.stack_any.search(vacancy.title)):
        return Decision(False, "role")
    if _other_role(vacancy, rules):
        return Decision(False, "title")
    if not rules.stack_any.search(haystack):
        return Decision(False, "stack")
    if rules.others and rules.others.search(haystack) and not rules.mine.search(haystack):
        return Decision(False, "framework")
    if rules.seniority_title.search(vacancy.title) and not rules.seniority_also.search(vacancy.title):
        return Decision(False, "seniority")
    if rules.experience.search(haystack):
        return Decision(False, "experience")
    if rules.residency.search(haystack):
        return Decision(False, "residency")
    if vacancy.remote is False and vacancy.location and not rules.home_cities.search(vacancy.location):
        return Decision(False, "office_location")
    return Decision(True)


def _other_role(vacancy: Vacancy, rules: Rules) -> bool:
    """The title names another role (backend, QA, intern, Java...) and nothing of the candidate's.
    A Telegram "title" is just the post's first line: trusted only if it reads like a role."""
    title = vacancy.title
    if not (rules.title_reject and rules.title_reject.search(title)):
        return False
    if rules.title_keep and rules.title_keep.search(title):
        return False
    return vacancy.source != "telegram" or bool(rules.role_title and rules.role_title.search(title))


def term(name: str) -> str:
    """Technology name -> pattern: whole word, "js" suffix optional (Vue = Vue.js = VueJS, React != Reactive)."""
    base = name.casefold()
    for suffix in (".js", "js"):
        if base.endswith(suffix) and len(base) > len(suffix):
            base = base[: -len(suffix)]
            break
    return rf"\b{re.escape(base)}(?:\.?js)?\b"


def _any_of(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)
