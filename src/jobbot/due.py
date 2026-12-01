"""Cheap pre-check for automatic calls (the hourly Worker and the backup cron): is a real run due?
Standard library only (runs before pip install)."""

import os
import sys
from datetime import datetime
from pathlib import Path

from jobbot.schedule import MINSK, is_due
from jobbot.state_store import load_state


def main() -> None:
    state_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("state/state.json")
    next_run = load_state(state_path).next_run
    due = is_due(datetime.now(MINSK), next_run)
    print(f"next_run={next_run} due={due}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a") as f:
            f.write(f"due={'true' if due else 'false'}\n")


if __name__ == "__main__":
    main()
