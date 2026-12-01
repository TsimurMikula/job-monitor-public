from pathlib import Path

from jobbot.profile import load_profile, load_profiles

CONFIG = Path(__file__).parents[1] / "config"


def test_stack_is_read_from_the_profile_header(tmp_path):
    path = tmp_path / "profile.md"
    path.write_text(
        "---\nframeworks: [Angular, React]\nbackend: [NestJS]\nskills: [RxJS]\nlearning: [Docker]\n---\n"
        "# Профиль\nТекст для нейросети.\n",
        encoding="utf-8",
    )

    profile = load_profile(path)

    assert profile.frameworks == ["Angular", "React"]
    assert profile.backend == ["NestJS"]
    assert profile.skills == ["RxJS"]
    assert profile.learning == ["Docker"]
    assert "Текст для нейросети." in profile.text and "frameworks" not in profile.text


def test_real_profile_has_angular_as_a_framework():
    assert "Angular" in load_profile(CONFIG / "profile.md").frameworks


def test_ai_tools_reach_the_prompt_only_if_the_profile_names_them(tmp_path):
    path = tmp_path / "ai.md"
    path.write_text("---\nframeworks: [React]\nai_tools: [Claude Code, Cursor]\n---\nТекст.\n", encoding="utf-8")

    assert "Claude Code, Cursor" in load_profile(path).text
    assert "ИИ-инструменты" not in load_profile(CONFIG / "profile.md").text


def test_every_track_has_its_profile():
    profiles = load_profiles(CONFIG)

    assert list(profiles) == ["angular", "ai"]
    assert "React" in profiles["ai"].frameworks and "React" not in profiles["angular"].frameworks
