"""Runs the translators with stand-ins for Claude Code and opencode.

The events copy what the real tools printed (Claude Code 2.1.358 and opencode
1.19.6) when pointed at a pretend model.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from factory.config import load_config

VERDICT = {"verdict": "passed", "reason": "Fine", "problems": []}
REPOSITORY = Path(__file__).parent.parent


@pytest.fixture
def run_translator(tmp_path):
    """Run a translator with a tool that prints the given events."""

    def run(tool, arguments, events, task=None, exit_code=0):
        (tmp_path / "events").write_text(
            "".join(json.dumps(event) + "\n" for event in events)
        )
        program = tmp_path / tool
        program.write_text(
            f"#!{sys.executable}\nimport json, os, pathlib, sys\n"
            f"here = pathlib.Path({str(tmp_path)!r})\n"
            "seen = {'arguments': sys.argv[1:], 'environment': dict(os.environ)}\n"
            "seen['task'] = json.load(sys.stdin)\n"
            "(here / 'seen').write_text(json.dumps(seen))\n"
            "print((here / 'events').read_text(), end='')\n"
            f"sys.exit({exit_code})\n"
        )
        program.chmod(0o755)
        (tmp_path / "instructions.md").write_text("Be careful")
        name = {"claude": "factory-claude", "opencode": "factory-opencode"}[tool]
        result = subprocess.run(
            [
                Path(sys.executable).with_name(name),
                *("--model", "a-model"),
                *("--instructions", tmp_path / "instructions.md"),
                *arguments,
            ],
            input=json.dumps(task or {"stage": "reviewing"}),
            env=os.environ
            | {"PATH": f"{tmp_path}:{os.environ['PATH']}", "ANTHROPIC_API_KEY": "x"},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        result.events = [json.loads(line) for line in result.stdout.splitlines()]
        result.seen = json.loads((tmp_path / "seen").read_text())
        return result

    return run


CLAUDE = ["--cost-cap-usd", "2", "--tools", "Read"]


def claude_step(message_id, *content):
    usage = {
        "input_tokens": 100,
        "output_tokens": 1,
        "cache_read_input_tokens": 10,
        "cache_creation_input_tokens": 5,
    }
    message = {"id": message_id, "content": list(content), "usage": usage}
    return {"type": "assistant", "message": message}


def claude_result(**fields):
    model = {
        "inputTokens": 200,
        "outputTokens": 40,
        "cacheReadInputTokens": 20,
        "cacheCreationInputTokens": 10,
    }
    return {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": "session-1",
        "result": "done",
        "total_cost_usd": 0.25,
        "modelUsage": {"a-model": model},
    } | fields


def test_claude_reports_usage_tool_calls_and_an_answer(run_translator, tmp_path):
    read = {
        "type": "tool_use",
        "id": "call-1",
        "name": "Read",
        "input": {"file_path": f"{tmp_path}/src/a.py"},
    }
    output = {"type": "tool_result", "tool_use_id": "call-1", "content": "12345"}
    limit = {"status": "allowed_warning", "utilization": 0.9}
    result = run_translator(
        "claude",
        CLAUDE,
        [
            {"type": "system", "subtype": "init"},
            claude_step("step-1", {"type": "text", "text": "Reading"}),
            claude_step("step-1", read),
            {"type": "user", "message": {"content": [output]}},
            {"type": "rate_limit_event", "rate_limit_info": limit},
            claude_result(structured_output=VERDICT),
        ],
    )

    call = {
        "tool": "Read",
        "target": "src/a.py",
        "result_characters": 5,
        "failed": False,
    }
    first, second, third, last = result.events
    # Both messages belong to one step, so its tokens count once.
    assert first["usage"]["input_tokens"] == 100
    assert second == {"tool_call": call}
    assert third["usage"] == {
        "input_tokens": 200,
        "output_tokens": 40,
        "cache_read_tokens": 20,
        "cache_write_tokens": 10,
        "estimated_cost_usd": 0.25,
        "usage_limit_hit": "allowed_warning, used 0.9",
    }
    assert last == {"answer": VERDICT}


def test_claude_uses_the_subscription_and_ignores_project_settings(run_translator):
    result = run_translator(
        "claude", CLAUDE, [claude_result(structured_output=VERDICT)]
    )

    arguments = result.seen["arguments"]
    assert "ANTHROPIC_API_KEY" not in result.seen["environment"]
    assert "--bare" not in arguments
    assert arguments[arguments.index("--setting-sources") + 1] == ""


@pytest.mark.parametrize(
    "ending",
    [
        [],
        [claude_result()],
        [claude_result(is_error=True, result="Not signed in")],
        [claude_result(subtype="error_max_budget_usd", is_error=True)],
    ],
)
def test_claude_without_an_answer_is_a_failure(run_translator, ending):
    result = run_translator("claude", CLAUDE, ending)

    assert result.returncode == 1
    assert "no answer" in result.stderr
    assert not any("answer" in event for event in result.events)


def test_a_planning_session_is_resumed(run_translator):
    plan = {"say": "Hello", "proposals": []}
    result = run_translator(
        "claude",
        [*CLAUDE, "--plan"],
        [claude_step("step-9"), claude_result(structured_output=plan)],
        task={"session": "session-1", "message": "Hi"},
    )

    arguments = result.seen["arguments"]
    assert arguments[arguments.index("--resume") + 1] == "session-1"
    assert result.seen["task"] == {"message": "Hi"}
    # A step's own tokens would replace the higher total from earlier turns.
    assert [event["usage"]["input_tokens"] for event in result.events[:-1]] == [200]
    assert result.events[-1] == {"answer": plan | {"session": "session-1"}}


def opencode_step(cost):
    tokens = {
        "input": 100,
        "output": 20,
        "reasoning": 5,
        "cache": {"read": 7, "write": 0},
    }
    return {"type": "step_finish", "part": {"cost": cost, "tokens": tokens}}


def opencode_text(text):
    return {"type": "text", "part": {"text": text}}


@pytest.mark.parametrize("wrapping", ["{}", "```json\n{}\n```"])
def test_opencode_adds_up_its_steps(run_translator, wrapping):
    failed = {"status": "error", "input": {"filePath": ".env"}, "error": "Refused"}
    result = run_translator(
        "opencode",
        [],
        [
            {"type": "step_start"},
            opencode_text("Let me look."),
            {"type": "tool_use", "part": {"tool": "read", "state": failed}},
            opencode_step(0.25),
            {"type": "step_start"},
            opencode_text(wrapping.replace("{}", json.dumps(VERDICT))),
            opencode_step(0.5),
        ],
    )

    call, _, usage, answer = result.events
    assert call["tool_call"]["failed"]
    assert usage["usage"] == {
        "input_tokens": 200,
        "output_tokens": 50,
        "cache_read_tokens": 14,
        "cache_write_tokens": 0,
        "charged_cost_usd": 0.75,
    }
    assert answer == {"answer": VERDICT}


def test_opencode_may_only_read(run_translator):
    events = [opencode_text(json.dumps(VERDICT))]
    result = run_translator("opencode", [], events)

    environment = result.seen["environment"]
    settings = json.loads(environment["OPENCODE_CONFIG_CONTENT"])
    permissions = settings["agent"]["factory"]["permission"]
    assert permissions["*"] == "deny"
    assert {name for name, rule in permissions.items() if rule != "deny"} == {
        "read",
        "glob",
        "grep",
    }
    assert environment["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"


@pytest.mark.parametrize(
    ("events", "exit_code"),
    [
        ([opencode_text("Looks good to me")], 0),
        ([{"type": "error", "error": {"name": "APIError"}}], 0),
        ([opencode_text(json.dumps(VERDICT))], 1),
    ],
)
def test_opencode_without_a_clear_answer_is_a_failure(
    run_translator, events, exit_code
):
    result = run_translator("opencode", [], events, exit_code=exit_code)

    assert result.returncode == 1
    assert result.events == []


def test_this_repositorys_settings_load():
    config = load_config(REPOSITORY / "factory.toml")

    for agent in config.agents.values():
        instructions = agent.command[agent.command.index("--instructions") + 1]
        assert Path(instructions).is_file()
        assert agent.model in agent.command
