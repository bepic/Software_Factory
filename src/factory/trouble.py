"""What went wrong at a step of a story, in one plain sentence."""

from typing import Any

from factory.factory_sentences import find_factory_sentence
from factory.processes import COST_LIMIT_REACHED
from factory.step import NO_FIX_ROUNDS_LEFT
from factory.step_names import STEP_NAMES


def describe_trouble(attempt: dict[str, Any]) -> str:
    """Say what went wrong during a finished attempt. Empty if nothing did.

    What the owner decides, a question to them and a wait for Claude are no trouble.
    """
    agent = (attempt["worker"] or "").replace("_", " ")
    if attempt["limit_reached"]:
        is_cost = attempt["limit_reached"].startswith(COST_LIMIT_REACHED)
        kind = "cost" if is_cost else "time"
        return f"The {agent} reached its {kind} limit and was stopped."
    if attempt["result"] == "failed" or attempt["reason"].endswith(NO_FIX_ROUNDS_LEFT):
        return find_factory_sentence(attempt)
    if attempt["unusable_runs"]:
        return f"The factory couldn't use the {agent}'s work."
    if attempt["restarts"]:
        return "The step was interrupted and started again."
    if attempt["result"] == "blocked":
        return "The step got stuck and waited for you."
    return ""


def find_troubles(story: dict[str, Any]) -> list[tuple[str, str]]:
    """Return each stage where something went wrong and what did, oldest first."""
    return [
        (attempt["stage"], sentence)
        for attempt in story["attempts"]
        if (sentence := describe_trouble(attempt))
    ]


def list_broken_stages(story: dict[str, Any]) -> list[str]:
    """List the stages where a story had trouble, once each, in their usual order."""
    broken = {stage for stage, _ in find_troubles(story)}
    return [stage for stage in STEP_NAMES if stage in broken]
