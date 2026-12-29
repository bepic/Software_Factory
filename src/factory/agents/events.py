"""What every translator writes for the runner, and the answers it may ask for."""

import json
import sys
from pathlib import Path
from typing import Any

from factory.in_short import REQUIREMENT
from factory.story_parts import STORY_PARTS

TARGET_KEPT = 200
# The inputs that best say what a call was about, most telling first.
TARGET_INPUTS = ("file_path", "filePath", "command", "pattern", "path")

_TEXT = {"type": "string"}
_TEXTS = {"type": "array", "items": _TEXT}
_ENTITY = {
    "type": "object",
    "properties": {"kind": _TEXT, "name": _TEXT},
    "required": ["kind", "name"],
    "additionalProperties": False,
}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


VERDICT_SCHEMA = _object(
    {
        "verdict": {"type": "string", "enum": ["passed", "failed", "ask_owner"]},
        "reason": _TEXT,
        "problems": _TEXTS,
        "in_short": _TEXT | {"description": REQUIREMENT},
    }
)
_BODY = {
    "type": "object",
    "description": "The body of a story needs all of these fields:\n"
    + "\n".join(f"- {name}: {part.requirement}" for name, part in STORY_PARTS.items()),
}
PLAN_SCHEMA = _object(
    {
        "say": _TEXT,
        "proposals": {
            "type": "array",
            "items": _object(
                {
                    "kind": {"type": "string", "enum": ["goal", "epic", "story"]},
                    "name": _TEXT,
                    "reason": _TEXT,
                    "body": _BODY,
                    "part_of": {"anyOf": [_ENTITY, {"type": "null"}]},
                    "built_on": {"type": "array", "items": _ENTITY},
                }
            ),
        },
    }
)


def write_event(name: str, value: dict[str, Any]) -> None:
    print(json.dumps({name: value}), flush=True)


def write_tool_call(tool: str, inputs: Any, result: Any, failed: bool) -> None:
    text = result if isinstance(result, str) else json.dumps(result)
    write_event(
        "tool_call",
        {
            "tool": tool,
            "target": _describe_target(inputs),
            "result_characters": len(text),
            "failed": failed,
        },
    )


def write_problem(problem: str) -> None:
    """Explain a failure. The runner keeps the end of standard error."""
    print(problem, file=sys.stderr, flush=True)


def _describe_target(inputs: Any) -> str:
    if not isinstance(inputs, dict):
        return ""
    for name in TARGET_INPUTS:
        if inputs.get(name):
            return _shorten_path(str(inputs[name]))[:TARGET_KEPT]
    return ""


def _shorten_path(target: str) -> str:
    # Every story has its own folder, which would hide that it's the same file.
    return target.removeprefix(f"{Path.cwd()}/")
