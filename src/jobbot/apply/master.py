"""Master CV (config/apply/master.yaml): the only source of facts for tailored CVs.
Every fact is stored in Russian and English, so the two versions never drift apart.

One master feeds several CV variants. The default variant is the top-level `file_stem`, `headline` and
`header_stack`; `variants` add others (e.g. `ai`) with their own header, section order and skill groups.
A skill group, a project or a fact marked `only: [ai]` shows up only in those variants (`null` is the default
one); `own_projects` (personal projects) never count as work experience."""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

DEFAULT_SECTIONS = ["summary", "skills", "experience", "workflow", "own_projects", "previous", "education",
                    "languages"]
SECTIONS = set(DEFAULT_SECTIONS)


@dataclass
class Variant:
    name: str | None  # None = the default CV
    file_stem: str  # PDF name without the language suffix, e.g. Petrov_Ivan_Frontend_Angular_CV
    headline: dict[str, str]
    header_stack: list[str]  # key skills on one line under the headline
    sections: list[str]  # CV sections in order
    skill_groups: list[dict]  # in CV order

    def shows(self, item: dict) -> bool:
        """A group, project or fact without `only` is in every variant; with it, only in the listed ones."""
        return "only" not in item or self.name in item["only"]


@dataclass
class Master:
    name: dict[str, str]
    file_stem: str
    headline: dict[str, str]
    location: dict[str, str]
    links: dict[str, str]
    skill_groups: list[dict]  # all groups, in master order: {"ru", "en", "id"?, "only"?, "skills": {name: [synonyms]}}
    learning: list[str]  # studying now: shown only as "learning", never as a skill
    languages: list[dict[str, str]]
    projects: list[dict]  # jobs: the "experience" section, counted in experience years
    education: list[dict[str, str]]
    previous: list[dict[str, str]]  # work outside development: one line each, not counted as experience
    facts: dict[str, dict]  # fact id -> {"ru", "en", "project", "only"?}
    header_stack: list[str] = field(default_factory=list)
    workflow: list[dict[str, str]] = field(default_factory=list)  # how the owner works with AI agents: one line each
    own_projects: list[dict] = field(default_factory=list)  # personal projects: the "own_projects" section
    variants: dict[str, Variant] = field(default_factory=dict)

    @property
    def skills(self) -> dict[str, list[str]]:
        """All skills of all groups, in the master's order: canonical name -> synonyms."""
        return {name: synonyms for g in self.skill_groups for name, synonyms in g["skills"].items()}

    def skill_names(self) -> set[str]:
        """Lowercased skill names and synonyms of every group (not `learning`)."""
        return {n.lower() for name, synonyms in self.skills.items() for n in [name, *synonyms]}

    def known_terms(self, variant: Variant) -> set[str]:
        """Everything this CV may say the candidate knows or studies: skills, learning, stacks of its projects."""
        stacks = {t.lower() for p in self.shown_projects(variant) for t in p.get("stack", [])}
        return self.skill_names() | {t.lower() for t in self.learning} | stacks

    def project(self, project_id: str) -> dict | None:
        return next((p for p in [*self.projects, *self.own_projects] if p["id"] == project_id), None)

    def is_own(self, project_id: str) -> bool:
        return any(p["id"] == project_id for p in self.own_projects)

    def variant(self, name: str | None) -> Variant:
        if name is None:
            return Variant(None, self.file_stem, self.headline, self.header_stack, DEFAULT_SECTIONS,
                           [g for g in self.skill_groups if "only" not in g])
        if name not in self.variants:
            raise KeyError(name)
        return self.variants[name]

    def shown_projects(self, variant: Variant) -> list[dict]:
        """Jobs and personal projects of this variant: their section is in it and `only` allows it."""
        listed = [*(self.projects if "experience" in variant.sections else []),
                  *(self.own_projects if "own_projects" in variant.sections else [])]
        return [p for p in listed if variant.shows(p)]

    def required_facts(self, variant: Variant) -> list[str]:
        """Facts a CV of this variant must hold: every fact of the projects it shows, minus other variants' ones."""
        ids = {p["id"] for p in self.shown_projects(variant)}
        return [fid for fid, f in self.facts.items() if f["project"] in ids and variant.shows(f)]

    def experience_years(self, today: date) -> float:
        """From the earliest job start to the latest end (today for a current job), months counted
        inclusively, as LinkedIn does: 05.2023–10.2026 is 3 years 6 months. Own projects do not count."""
        y, m = min(_month(p["start"]) for p in self.projects)
        ends = [_month(p["end"]) if p.get("end") else (today.year, today.month) for p in self.projects]
        end_y, end_m = max(ends)
        return ((end_y - y) * 12 + end_m - m + 1) / 12


def load_master(path: Path) -> Master:
    return parse_master(yaml.safe_load(path.read_text(encoding="utf-8")))


def parse_master(data: dict) -> Master:
    own = data.get("own_projects") or []
    facts = {f["id"]: {"ru": f["ru"], "en": f["en"], "project": p["id"], **({"only": f["only"]} if "only" in f else {})}
             for p in [*data["projects"], *own] for f in p.get("facts", [])}
    groups = [{**g["group"], **{k: g[k] for k in ("id", "only") if k in g},
               "skills": {k: v or [] for k, v in g["skills"].items()}} for g in data["skills"]]
    master = Master(
        name=data["name"], file_stem=data["file_stem"], headline=data["headline"], location=data["location"],
        links=data.get("links") or {}, skill_groups=groups,
        learning=data.get("learning") or [], languages=data.get("languages") or [],
        projects=data["projects"], education=data.get("education") or [], facts=facts,
        previous=data.get("previous") or [], header_stack=data.get("header_stack") or [], own_projects=own,
        workflow=data.get("workflow") or [],
    )
    by_id = {g["id"]: g for g in groups if "id" in g}
    for name, v in (data.get("variants") or {}).items():
        if missing := [i for i in v.get("skill_groups", []) if i not in by_id]:
            raise ValueError(f"variants.{name}.skill_groups: no group with id {', '.join(missing)}")
        if bad := [s for s in v.get("sections", []) if s not in SECTIONS]:
            raise ValueError(f"variants.{name}.sections: unknown {', '.join(bad)}")
        variant = Variant(name, v["file_stem"], v["headline"], v.get("header_stack") or [],
                          v.get("sections") or DEFAULT_SECTIONS, [])
        variant.skill_groups = ([by_id[i] for i in v["skill_groups"]] if "skill_groups" in v
                                else [g for g in groups if variant.shows(g)])
        master.variants[name] = variant
    for variant in [master.variant(None), *master.variants.values()]:
        if unknown := [s for s in variant.header_stack if s.lower() not in master.skill_names()]:
            where = f"variants.{variant.name}.header_stack" if variant.name else "header_stack"
            raise ValueError(f"{where}: not master skills: {', '.join(unknown)}")
    return master


def _month(value: str) -> tuple[int, int]:
    """'2022-04' -> (2022, 4)."""
    y, m = str(value).split("-")[:2]
    return int(y), int(m)
