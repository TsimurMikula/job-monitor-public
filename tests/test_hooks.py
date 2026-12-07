"""Claude Code hooks of this repository (scripts/hooks/, wired in .claude/settings.json).

Each hook is run the way Claude Code runs it: a process with the hook JSON on stdin; exit 2 blocks the tool
(PreToolUse) or shows stderr to the agent (PostToolUse)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
HOOKS = ROOT / "scripts/hooks"


def run_hook(name: str, payload: dict, project: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(payload).encode("utf-8"),
                          capture_output=True, env={"CLAUDE_PROJECT_DIR": str(project), "SYSTEMROOT": "C:\\Windows"},
                          timeout=120)


def edit(path: str | Path, tool: str = "Edit") -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(ROOT),
            "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}}


def shell(command: str, tool: str = "Bash") -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(ROOT), "tool_input": {"command": command}}


@pytest.mark.parametrize("path", [
    ROOT / ".env",
    ROOT / ".env.local",
    ROOT / "infra" / ".env",
    ROOT / ".claude" / "settings.local.json",
    ROOT / "config" / "apply" / "contacts.local.yaml",
    ROOT / "config" / "apply" / "photo.local.jpg",
])
@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_editing_secrets_and_contacts_is_blocked_with_a_reason(path, tool):
    r = run_hook("protect_private.py", edit(path, tool))

    assert r.returncode == 2
    assert "запрещено" in r.stderr.decode("utf-8")


def test_a_windows_path_with_backslashes_and_another_case_is_still_blocked():
    path = str(ROOT / ".claude" / "settings.local.json").replace("/", "\\").upper()

    assert run_hook("protect_private.py", edit(path)).returncode == 2


@pytest.mark.parametrize("path", [
    ROOT / "src" / "jobbot" / "scoring.py",
    ROOT / "config" / "apply" / "master.yaml",  # personal, but the apply skills edit it: the export check guards it
    ROOT / "applications" / "x" / "cv-ru.json",
    ROOT / ".venv" / "pyvenv.cfg",
    ROOT / "docs" / "env.md",
])
def test_ordinary_files_can_be_edited(path):
    r = run_hook("protect_private.py", edit(path, "Write"))

    assert (r.returncode, r.stderr) == (0, b"")


def test_a_notebook_path_is_checked_too():
    payload = {"tool_name": "NotebookEdit", "cwd": str(ROOT), "tool_input": {"notebook_path": str(ROOT / ".env")}}

    assert run_hook("protect_private.py", payload).returncode == 2


@pytest.mark.parametrize("command", ["cat .env", "type .env.local", "Get-Content ./infra/.env",
                                     "echo GROQ_API_KEY=x >> .env"])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_a_shell_command_that_touches_env_files_is_blocked(command, tool):
    assert run_hook("protect_private.py", shell(command, tool)).returncode == 2


def test_a_blocked_shell_command_tells_the_agent_to_reword_a_mere_mention():
    # The hook sees only text: a commit message that names the file is blocked too (seen live in 7b).
    r = run_hook("protect_private.py", shell('git commit -m "ключи не в .env"'))

    assert r.returncode == 2
    assert "напиши иначе" in r.stderr.decode("utf-8")


@pytest.mark.parametrize("command", [".venv/Scripts/python -m pytest -q", "git status", "pip install python-dotenv"])
def test_other_shell_commands_pass(command):
    assert run_hook("protect_private.py", shell(command)).returncode == 0


# ---------------------------------------------------------------- tests after an edit

def post_edit(path: Path, project: Path) -> dict:
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(project),
            "tool_input": {"file_path": str(path)}}


def project_with_test(tmp_path: Path, body: str) -> Path:
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "code.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tests" / "test_code.py").write_text(body, encoding="utf-8")
    return tmp_path


def test_a_failing_test_after_an_edit_in_src_reaches_the_agent(tmp_path):
    project = project_with_test(tmp_path, "def test_sum():\n    assert 1 + 1 == 3\n")

    r = run_hook("run_tests.py", post_edit(project / "src" / "code.py", project), project)

    assert r.returncode == 2
    err = r.stderr.decode("utf-8")
    assert "src/code.py" in err and "test_sum" in err and "1 failed" in err


def test_green_tests_stay_silent(tmp_path):
    project = project_with_test(tmp_path, "def test_sum():\n    assert 1 + 1 == 2\n")

    r = run_hook("run_tests.py", post_edit(project / "tests" / "test_code.py", project), project)

    assert (r.returncode, r.stderr) == (0, b"")


def test_an_edit_outside_src_and_tests_runs_nothing(tmp_path):
    project = project_with_test(tmp_path, "def test_sum():\n    assert 1 + 1 == 3\n")
    (project / "docs").mkdir()

    r = run_hook("run_tests.py", post_edit(project / "docs" / "notes.md", project), project)

    assert (r.returncode, r.stderr) == (0, b"")


# ---------------------------------------------------------------- found in review

@pytest.mark.skipif(sys.platform != "win32", reason="Git Bash spells a Windows drive as /c/: Windows only")
def test_a_project_dir_in_git_bash_form_still_protects():
    git_bash_root = "/" + str(ROOT)[0].lower() + str(ROOT)[2:].replace("\\", "/")  # C:\x -> /c/x
    payload = edit(ROOT / ".claude" / "settings.local.json")

    r = subprocess.run([sys.executable, str(HOOKS / "protect_private.py")], input=json.dumps(payload).encode(),
                       capture_output=True, env={"CLAUDE_PROJECT_DIR": git_bash_root, "SYSTEMROOT": "C:\\Windows"})

    assert r.returncode == 2


@pytest.mark.parametrize("command", ["echo {} > .claude/settings.local.json",
                                     "Set-Content config/apply/contacts.local.yaml x"])
def test_a_shell_command_that_names_a_protected_file_is_blocked(command):
    assert run_hook("protect_private.py", shell(command, "PowerShell")).returncode == 2


def test_a_project_path_with_capital_letters_still_runs_the_tests(tmp_path):
    # paths are compared in lower case, but on Linux the folder must keep its case to be found
    project = project_with_test(tmp_path / "My Project", "def test_sum():\n    assert 1 + 1 == 3\n")

    r = run_hook("run_tests.py", post_edit(project / "src" / "code.py", project), project)

    assert r.returncode == 2 and "1 failed" in r.stderr.decode("utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Git Bash spells a Windows drive as /c/: Windows only")
def test_a_project_dir_in_git_bash_form_still_runs_the_tests(tmp_path):
    project = project_with_test(tmp_path, "def test_sum():\n    assert 1 + 1 == 3\n")
    git_bash = "/" + str(project)[0].lower() + str(project)[2:].replace("\\", "/")  # C:\x -> /c/x

    r = run_hook("run_tests.py", post_edit(project / "src" / "code.py", project), git_bash)

    assert r.returncode == 2 and "1 failed" in r.stderr.decode("utf-8")


def test_an_edit_of_a_hook_runs_the_tests(tmp_path):
    project = project_with_test(tmp_path, "def test_sum():\n    assert 1 + 1 == 3\n")
    (project / "scripts").mkdir()

    r = run_hook("run_tests.py", post_edit(project / "scripts" / "hook.py", project), project)

    assert r.returncode == 2
