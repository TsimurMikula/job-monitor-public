"""Candidate profiles, one per track (config/profile.md, config/ai-profile.md): stack in the YAML header,
free text below.

The stack is the single source for both the prefilter and the LLM prompt."""

from dataclasses import dataclass
from pathlib import Path

import yaml

ANGULAR, AI = "angular", "ai"  # the tracks, as in search/seen.yaml and config/applications.yaml
FILES = {ANGULAR: "profile.md", AI: "ai-profile.md"}

@dataclass(frozen=True)
class Profile:
    frameworks: list[str]  # frontend frameworks the candidate works with
    backend: list[str]  # backend stack for full-stack roles
    skills: list[str]
    learning: list[str]
    text: str  # for the LLM prompt: stack summary + free text


def load_profile(path: Path) -> Profile:
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    data = yaml.safe_load(header) or {}
    lists = {k: list(data.get(k) or []) for k in ("frameworks", "backend", "skills", "learning")}
    stack = "\n".join([
        "Стек кандидата:",
        f"- фронтенд-фреймворки: {', '.join(lists['frameworks'])}",
        f"- бэкенд (для фулстек-ролей): {', '.join(lists['backend']) or 'нет'}",
        f"- другие навыки: {', '.join(lists['skills'])}",
        f"- сейчас изучает: {', '.join(lists['learning']) or 'нет'}",
    ])
    if data.get("ai_tools"):
        stack += f"\n- ИИ-инструменты каждый день: {', '.join(data['ai_tools'])}"
    return Profile(**lists, text=stack + "\n\n" + body.strip())


def load_profiles(config: Path) -> dict[str, Profile]:
    """Track -> its profile, the main track first."""
    return {track: load_profile(config / name) for track, name in FILES.items()}
