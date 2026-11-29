from pathlib import Path

from jobbot.profile import load_profile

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
