"""Runs an agent that only reads, in opencode, on a GitHub Copilot plan."""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory.agents.events import (
    VERDICT_SCHEMA,
    write_event,
    write_problem,
    write_tool_call,
)

AGENT = "factory"
# Subagents are refused with the rest: opencode leaves their cost out.
PERMISSIONS = {
    "*": "deny",
    "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny"},
    "glob": "allow",
    "grep": "allow",
}
FENCED = re.compile(r"\A```(?:json)?\n(.*)\n```\Z", re.DOTALL)


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory-opencode")
    parser.add_argument("--model", required=True, help="provider/model")
    parser.add_argument("--instructions", required=True, type=Path)
    arguments = parser.parse_args()
    command = ["opencode", "run", "--pure", "--format", "json"]
    command += ["--agent", AGENT, "--model", arguments.model]
    # Without a title, opencode asks a model for one and leaves out its cost.
    command += ["--title", "Factory review"]
    process = subprocess.Popen(
        command,
        env=os.environ | build_settings(arguments.instructions.read_text()),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    process.stdin.write(json.dumps(json.load(sys.stdin), indent=2))
    process.stdin.close()
    stream = OpencodeStream()
    stream.read(process.stdout)
    exit_code = process.wait()
    if stream.problem or exit_code != 0:
        write_problem(f"opencode failed ({exit_code}): {stream.problem}")
        sys.exit(1)
    try:
        answer = parse_final_text(stream.final_text)
    except ValueError:
        write_problem(f"The answer is not JSON: {stream.final_text}")
        sys.exit(1)
    write_event("answer", answer)


def build_settings(instructions: str) -> dict[str, str]:
    prompt = (
        f"{instructions}\n\nEnd with one JSON object and nothing else. It must match "
        f"this schema:\n{json.dumps(VERDICT_SCHEMA)}\n"
    )
    agent = {"mode": "primary", "prompt": prompt, "permission": PERMISSIONS}
    return {
        "OPENCODE_CONFIG_CONTENT": json.dumps({"agent": {AGENT: agent}}),
        # The lead could otherwise loosen its reviewer's settings.
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
    }


def parse_final_text(text: str) -> Any:
    fenced = FENCED.match(text.strip())
    return json.loads(fenced.group(1) if fenced else text)


@dataclass
class OpencodeStream:
    """Follows opencode's events, passing on usage and tool calls."""

    final_text: str = ""
    problem: str = ""
    tokens: Counter = field(default_factory=Counter)
    cost: float = 0

    def read(self, lines: Iterable[str]) -> None:
        for line in lines:
            event = json.loads(line)
            match event.get("type"):
                case "step_start":
                    # Only the last step's text is the answer.
                    self.final_text = ""
                case "text":
                    self.final_text += event["part"]["text"]
                case "tool_use":
                    state = event["part"]["state"]
                    write_tool_call(
                        event["part"]["tool"],
                        state["input"],
                        state.get("output") or state.get("error") or "",
                        state["status"] == "error",
                    )
                case "step_finish":
                    self._add_step(event["part"])
                case "error":
                    self.problem = json.dumps(event["error"])

    def _add_step(self, step: dict[str, Any]) -> None:
        tokens = step["tokens"]
        self.tokens["input_tokens"] += tokens["input"]
        # Reasoning is charged as output.
        self.tokens["output_tokens"] += tokens["output"] + tokens["reasoning"]
        self.tokens["cache_read_tokens"] += tokens["cache"]["read"]
        self.tokens["cache_write_tokens"] += tokens["cache"]["write"]
        self.cost += step["cost"]
        write_event("usage", dict(self.tokens) | {"charged_cost_usd": self.cost})
