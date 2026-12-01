"""Cheap rule-based filter: drops only clearly unsuitable vacancies before the LLM."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from jobbot.profile import AI, ANGULAR, Profile
from jobbot.vacancy import Vacancy

TELEGRAM_HEAD = 300  # chars
NOT_AI = "not AI"


@dataclass(frozen=True)
class AiRules:
    """The AI track (section `ai` of config/filters.yaml)."""

    names: re.Pattern  # a job name that is an AI-track role by itself
    topics: re.Pattern  # AI in the job name: counts next to one of `roles`
    roles: re.Pattern
    phrases: re.Pattern  # AI development in the text of a vacancy with an ordinary name
    title_reject: re.Pattern  # another role or language in the job name

    def named_in(self, title: str) -> bool:
        return bool(self.names.search(title) or self.topics.search(title) and self.roles.search(title))

    def described_in(self, v: Vacancy) -> bool:
        """A Telegram "title" is just the post's first line: the role may be a little below."""
        head = v.title + (" " + v.text[:TELEGRAM_HEAD] if v.source == "telegram" else "")
        return bool(self.roles.search(head) and self.phrases.search(v.text))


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
    ai: AiRules
    role_title: re.Pattern | None = None  # a developer role in the title (only for role_sources)
    role_sources: frozenset[str] = frozenset()
    title_reject: re.Pattern | None = None  # clearly another role in the title
    title_keep: re.Pattern | None = None  # ...unless the title also names frontend/fullstack/a profile framework


@dataclass(frozen=True)
class Decision:
    keep: bool
    reason: str | None = None  # why the main track rejected it (if no track keeps it)
    tracks: tuple[str, ...] = ()  # the tracks it fits: whose profile the LLM judges by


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
        ai=AiRules(**{key: _any_of(patterns) for key, patterns in data["ai"].items()}),
    )


def prefilter(vacancy: Vacancy, rules: Rules) -> Decision:
    """Keep a vacancy that fits at least one track."""
    angular, ai = _angular_reason(vacancy, rules), _ai_reason(vacancy, rules)
    if angular and ai:
        return Decision(False, angular if ai == NOT_AI else ai)
    if angular or ai:
        return Decision(True, tracks=(AI,) if angular else (ANGULAR,))
    # Both fit. A clear one saves an LLM call, an unclear one is judged by both profiles.
    if rules.ai.named_in(vacancy.title):
        clear = not (rules.title_keep.search(vacancy.title) or rules.mine.search(_haystack(vacancy)))
        return Decision(True, tracks=(AI,) if clear else (ANGULAR, AI))
    return Decision(True, tracks=(ANGULAR,) if rules.mine.search(vacancy.title) else (ANGULAR, AI))


def _haystack(vacancy: Vacancy) -> str:
    return " ".join([vacancy.title, vacancy.text, *vacancy.skills])


def _angular_reason(vacancy: Vacancy, rules: Rules) -> str | None:
    haystack = _haystack(vacancy)
    if (vacancy.source in rules.role_sources and rules.role_title
            and not rules.role_title.search(vacancy.title) and not rules.stack_any.search(vacancy.title)):
        return "role"
    if _other_role(vacancy, rules):
        return "title"
    if not rules.stack_any.search(haystack):
        return "stack"
    if rules.others and rules.others.search(haystack) and not rules.mine.search(haystack):
        return "framework"
    return _common_reason(vacancy, rules)


def _ai_reason(vacancy: Vacancy, rules: Rules) -> str | None:
    named = rules.ai.named_in(vacancy.title)
    if not (named or rules.ai.described_in(vacancy)):
        return NOT_AI
    if rules.ai.title_reject.search(vacancy.title) and (named or _is_job_name(vacancy, rules)):
        return "title"
    return _common_reason(vacancy, rules)


def _common_reason(vacancy: Vacancy, rules: Rules) -> str | None:
    """Limits of the candidate, whatever the track."""
    haystack = _haystack(vacancy)
    if rules.seniority_title.search(vacancy.title) and not rules.seniority_also.search(vacancy.title):
        return "seniority"
    if rules.experience.search(haystack):
        return "experience"
    if rules.residency.search(haystack):
        return "residency"
    if vacancy.remote is False and vacancy.location and not rules.home_cities.search(vacancy.location):
        return "office_location"
    return None


def _other_role(vacancy: Vacancy, rules: Rules) -> bool:
    """The title names another role (backend, QA, intern, Java...) and nothing of the candidate's."""
    title = vacancy.title
    if not (rules.title_reject and rules.title_reject.search(title)):
        return False
    if rules.title_keep and rules.title_keep.search(title):
        return False
    return _is_job_name(vacancy, rules)


def _is_job_name(vacancy: Vacancy, rules: Rules) -> bool:
    """A Telegram "title" is just the post's first line: trusted only if it reads like a role."""
    return vacancy.source != "telegram" or bool(rules.role_title and rules.role_title.search(vacancy.title))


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
