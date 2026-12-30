"""Plays an agent. It follows a script instead of thinking, so it costs nothing.

The script lists, for each stage, what to do on the first run, the second, and
so on. The task received is appended to a log, so tests can check it.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

SAY_PASSED = {"answer": {"verdict": "passed", "reason": "Fine", "problems": []}}


def main() -> None:
    folder = Path(sys.argv[1])
    task = json.load(sys.stdin)
    log = folder / "tasks.jsonl"
    stage = task.get("stage", "planning")
    earlier = log.read_text().splitlines() if log.exists() else []
    turn = sum(json.loads(line)["stage"] == stage for line in earlier)
    with log.open("a") as file:
        entry = {
            "stage": stage,
            "task": task,
            "environment": sorted(os.environ),
            "id": os.getpid(),
            "folder": os.environ.get("PWD"),
        }
        file.write(json.dumps(entry) + "\n")
    turns = json.loads((folder / "script.json").read_text()).get(stage, [])
    act(turns[turn] if turn < len(turns) else {})


def act(action: dict) -> None:
    for path, text in action.get("write", {}).items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text)
    if command := action.get("shell"):
        subprocess.run(command, shell=True, check=True)
    for event in action.get("say", [SAY_PASSED]):
        print(event if isinstance(event, str) else json.dumps(event), flush=True)
    time.sleep(action.get("sleep", 0))
    sys.exit(action.get("exit", 0))


main()
