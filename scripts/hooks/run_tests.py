"""PostToolUse hook: after an edit of src/**.py, scripts/**.py or tests/** run the fast tests; a failure goes
back to the agent.

Exit 2 after a tool call shows stderr to the agent (the edit is already made), so it fixes the code before
the next step. Fast tests: everything but tests/test_export_repo.py (~25 s of git runs); the full
`pytest -q` is for before a commit. Takes ~12 s here.
"""

import json
import os
import subprocess
import sys

from protect_private import GIT_BASH_DRIVE, normal

FAST = ["-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider", "--ignore=tests/test_export_repo.py"]
TAIL = 40  # lines of pytest output the agent gets
TIMEOUT = 110  # seconds; the hook's own timeout in .claude/settings.json is 120


def watched(path: str, root: str) -> str | None:
    """The path relative to the project if an edit there should run the tests."""
    path, root = normal(path), normal(root)
    if not path.startswith(root + "/"):
        return None
    rel = path[len(root) + 1:]
    code = rel.startswith(("src/", "scripts/")) and rel.endswith(".py")
    return rel if rel.startswith("tests/") or code else None


def folder(root: str) -> str:
    """The project folder as it is spelled: `normal` lower-cases, and Linux would not find it then."""
    return os.path.normpath(GIT_BASH_DRIVE.sub(r"\1:/", root) if sys.platform == "win32" else root)


def main() -> int:
    call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    root = os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or os.getcwd()
    args = call.get("tool_input") or {}
    rel = watched(args.get("file_path") or args.get("notebook_path") or "", root)
    if not rel:
        return 0
    try:
        run = subprocess.run([sys.executable, *FAST], cwd=folder(root), capture_output=True, timeout=TIMEOUT,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        sys.stderr.buffer.write(f"Хук run_tests: после правки {rel} тесты не уложились в {TIMEOUT} с — "
                                f"похоже, что-то зависло.\n".encode("utf-8"))
        return 2
    if run.returncode == 0:
        return 0
    out = (run.stdout + run.stderr).decode("utf-8", "replace").strip().splitlines()
    sys.stderr.buffer.write((f"Хук run_tests: после правки {rel} быстрые тесты упали. Почини, прежде чем идти "
                             f"дальше:\n" + "\n".join(out[-TAIL:]) + "\n").encode("utf-8"))
    return 2


if __name__ == "__main__":
    sys.exit(main())
