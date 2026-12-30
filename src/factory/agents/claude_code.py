"""Runs an agent in Claude Code, on the subscription it is signed in with."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from factory.agents.events import (
    PLAN_SCHEMA,
    VERDICT_SCHEMA,
    write_event,
    write_problem,
    write_tool_call,
)

# With any of these set, Claude Code would bill an API account instead.
API_LOGINS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def main() -> None:
    arguments = read_arguments()
    task = json.load(sys.stdin)
    session = task.pop("session", None)
    process = subprocess.Popen(
        build_command(arguments, session),
        env={
            name: value for name, value in os.environ.items() if name not in API_LOGINS
        }
        | {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    process.stdin.write(json.dumps(task, indent=2))
    process.stdin.close()
    stream = ClaudeStream(is_resumed=session is not None)
    stream.read(process.stdout)
    process.wait()
    if stream.answer is None:
        write_problem(f"Claude Code gave no answer: {stream.problem}")
        if stream.refusal is not None:
            write_event("limit", _describe_limit(stream.refusal))
        sys.exit(1)
    if arguments.plan:
        stream.answer["session"] = stream.session
    write_event("answer", stream.answer)


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="factory-claude")
    parser.add_argument("--model", required=True)
    parser.add_argument("--instructions", required=True)
    parser.add_argument("--cost-cap-usd", required=True)
    parser.add_argument("--tools", required=True, help="the only tools it has")
    parser.add_argument(
        "--allow", action="append", default=[], help="a call it may make unasked"
    )
    parser.add_argument(
        "--restricted", action="store_true", help="keep it inside the project folder"
    )
    parser.add_argument(
        "--plan", action="store_true", help="hold a conversation and propose work"
    )
    return parser.parse_args()


def build_command(arguments: argparse.Namespace, session: str | None) -> list[str]:
    schema = PLAN_SCHEMA if arguments.plan else VERDICT_SCHEMA
    command = [
        *("claude", "-p", "--output-format", "stream-json", "--verbose"),
        *("--model", arguments.model),
        *("--append-system-prompt-file", arguments.instructions),
        *("--json-schema", json.dumps(schema)),
        *("--max-budget-usd", arguments.cost_cap_usd),
        *("--tools", arguments.tools),
        # Nobody is there to answer, so anything not allowed is refused.
        *("--permission-mode", "dontAsk"),
        # An agent can edit the project's own settings, hooks included.
        *("--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands"),
    ]
    if arguments.allow:
        command += ["--allowedTools", *arguments.allow]
    if arguments.restricted:
        command.append("--restricted")
    if session:
        command += ["--resume", session]
    elif not arguments.plan:
        command.append("--no-session-persistence")
    return command


def _describe_limit(refusal: dict[str, Any]) -> dict[str, Any]:
    resets_at = refusal.get("resetsAt")
    return {
        "kind": refusal.get("rateLimitType"),
        # A time in another form is as good as none, and must not lose the work.
        "resets_at": resets_at if isinstance(resets_at, int | float) else None,
    }


@dataclass
class ClaudeStream:
    """Follows Claude Code's events, passing on what the runner records."""

    # A resumed session reports totals that include its earlier turns.
    is_resumed: bool = False
    answer: dict[str, Any] | None = None
    session: str | None = None
    problem: str = "it stopped without a result"
    limit_hit: str | None = None
    # The last message about a limit, if it says that Claude refuses to go on.
    refusal: dict[str, Any] | None = None
    steps: dict[str, dict[str, Any]] = field(default_factory=dict)
    open_calls: dict[str, dict[str, Any]] = field(default_factory=dict)

    def read(self, lines: Iterable[str]) -> None:
        for line in lines:
            event = json.loads(line)
            match event.get("type"):
                case "assistant":
                    self._read_step(event["message"])
                case "user":
                    self._read_tool_results(event["message"])
                case "rate_limit_event":
                    self._read_limit(event["rate_limit_info"])
                case "result":
                    self._read_result(event)

    def _read_step(self, message: dict[str, Any]) -> None:
        for block in message["content"]:
            if block["type"] == "tool_use":
                self.open_calls[block["id"]] = block
        if self.is_resumed or message["id"] in self.steps:
            # Several messages can belong to one step, each with the same usage.
            return
        self.steps[message["id"]] = message["usage"]
        steps = self.steps.values()
        # Output is only known at the end. These totals are for killed runs.
        self._write_usage(
            input_tokens=sum(step["input_tokens"] for step in steps),
            cache_read_tokens=sum(
                step.get("cache_read_input_tokens") or 0 for step in steps
            ),
            cache_write_tokens=sum(
                step.get("cache_creation_input_tokens") or 0 for step in steps
            ),
        )

    def _read_tool_results(self, message: dict[str, Any]) -> None:
        if isinstance(message["content"], str):
            return
        for block in message["content"]:
            call = self.open_calls.pop(block.get("tool_use_id"), None)
            if call is not None:
                write_tool_call(
                    call["name"],
                    call["input"],
                    block.get("content") or "",
                    bool(block.get("is_error")),
                )

    def _read_limit(self, limit: dict[str, Any]) -> None:
        if "unifiedWindows" in limit:
            # Passed on as it is, because the runner leaves out what is odd.
            write_event("allowance", limit["unifiedWindows"])
        self.refusal = limit if limit["status"] == "rejected" else None
        if limit["status"] != "allowed":
            used = limit.get("utilization")
            self.limit_hit = limit["status"] + (f", used {used}" if used else "")

    def _read_result(self, event: dict[str, Any]) -> None:
        self.session = event["session_id"]
        models = event["modelUsage"].values()
        # A crash can report zeros, which must not replace what is known.
        if models:
            self._write_usage(
                input_tokens=sum(model["inputTokens"] for model in models),
                output_tokens=sum(model["outputTokens"] for model in models),
                cache_read_tokens=sum(
                    model["cacheReadInputTokens"] for model in models
                ),
                cache_write_tokens=sum(
                    model["cacheCreationInputTokens"] for model in models
                ),
                estimated_cost_usd=event["total_cost_usd"],
            )
        if event["is_error"] or "structured_output" not in event:
            self.answer = None
            self.problem = (
                f"{event['subtype']}: {event.get('result') or event.get('errors')}"
            )
        else:
            self.answer = event["structured_output"]

    def _write_usage(self, **usage: Any) -> None:
        write_event("usage", usage | {"usage_limit_hit": self.limit_hit})
