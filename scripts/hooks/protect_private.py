"""PreToolUse hook: the agent does not edit secrets and contacts, and does not touch them from the shell.

Claude Code passes the tool call as JSON on stdin. Exit 2 blocks the call; stderr is the reason the agent sees.
Only standard library: it runs on every edit and every shell command.

Not here on purpose: the master CV and the application records are personal too, but the apply skills edit them
every day. What must not leave this computer is checked by scripts/export_public.py.
The Read tool is not checked: the apply skills read the contacts to fill forms (.env reads are denied in settings).
"""

import json
import os
import re
import sys

# Paths relative to the project, "/" separators, lower case.
PROTECTED = [
    (re.compile(r"(^|/)\.env(\.[^/]*)?$"), "секреты (.env) — ключи только в GitHub Secrets"),
    (re.compile(r"^\.claude/settings\.local\.json$"), "личные разрешения Claude Code — их меняет пользователь"),
    (re.compile(r"^config/apply/[^/]*\.local\.[^/]*$"), "контакты и фото (config/apply/*.local.*)"),
]
SHELL = [
    (re.compile(r"(?<![\w.-])\.env(\.\w+)?(?![\w.-])", re.IGNORECASE),
     "команда трогает файл .env — секреты агенту не нужны"),
    (re.compile(r"settings\.local\.json|config[/\\]apply[/\\][^\s/\\]*\.local\.", re.IGNORECASE),
     "команда трогает личные разрешения или контакты — их меняет пользователь"),
]
GIT_BASH_DRIVE = re.compile(r"^/([a-z])(/|$)", re.IGNORECASE)  # Git Bash spells C:\x as /c/x


def normal(path: str) -> str:
    path = GIT_BASH_DRIVE.sub(r"\1:/", path.replace("\\", "/"))
    return os.path.normpath(path).replace("\\", "/").lower()


def relative(path: str, root: str) -> str:
    path, root = normal(path), normal(root)
    return path[len(root) + 1:] if path.startswith(root + "/") else path


# The hook sees only the text of a command: a mention in a commit message or a note is blocked too.
# Text and code look alike (a heredoc may hold a script that reads the file), so no exception for text.
REWORD = ("Если файл только упомянут в тексте (сообщение коммита, заметка), напиши иначе, без имени файла")


def reason(call: dict, root: str) -> str | None:
    args = call.get("tool_input") or {}
    if "command" in args:
        why = next((why for pattern, why in SHELL if pattern.search(args["command"])), None)
        return f"{why}. {REWORD}" if why else None
    path = args.get("file_path") or args.get("notebook_path")
    if not path:
        return None
    rel = relative(path, root)
    return next((why for pattern, why in PROTECTED if pattern.search(rel)), None)


def main() -> int:
    call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    root = os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or os.getcwd()
    why = reason(call, root)
    if not why:
        return 0
    sys.stderr.buffer.write(f"Хук protect_private: запрещено — {why}. Если это правда нужно, попроси "
                            f"пользователя сделать это самому.\n".encode("utf-8"))
    return 2


if __name__ == "__main__":
    sys.exit(main())
