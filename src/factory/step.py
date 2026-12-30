"""One job in progress, and the ways it can end other than by passing."""

from dataclasses import dataclass
from typing import Any

import psycopg

from factory.clock import AwakeClock
from factory.config import Config
from factory.ledger import ClaudeLimit, NextJob, Result
from factory.processes import Answer
from factory.workspace import Workspace

# How often each stage may be sent back before the owner is asked.
MAX_FIX_ROUNDS = {"test_writing": 1, "building": 2}
# The status page recognizes older questions by these words, so they can't change.
NO_FIX_ROUNDS_LEFT = "No fix rounds are left. Approve to try again."


class CannotContinue(Exception):
    """Something outside the story is broken, so no agent can fix it."""


class RunRejected(Exception):
    """The agent hit a limit or changed something it may not change."""


class Interrupted(Exception):
    """The computer slept during the step, which then ended without a result."""


class StoppedAtLimit(Exception):
    """A Claude limit ended the step without a result."""

    def __init__(self, reason: str, limit: ClaudeLimit) -> None:
        super().__init__(reason)
        self.limit = limit


@dataclass
class Step:
    connection: psycopg.Connection
    config: Config
    job_id: int
    stage: str
    fix_round: int
    story_id: int
    context: dict[str, Any]
    workspace: Workspace
    start_commit: str
    # Open for the whole step, so it tells whether the computer slept meanwhile.
    clock: AwakeClock
    # The latest agent run, so the verdict can point to it.
    run_id: int | None = None

    def find_evidence(self, key: str) -> Any:
        """Return the newest evidence recorded under a key for this story."""
        for verdict in reversed(self.context["verdicts"]):
            if key in verdict["evidence"]:
                return verdict["evidence"][key]
        return None


def send_back(
    step: Step,
    stage: str,
    reason: str,
    problems: list[str],
    commit: str,
    in_short: str | None = None,
) -> Result:
    """Give a writing stage another round, or ask the owner once they run out.

    Pass the agent's sentence only if the agent itself found what is wrong.
    """
    next_round = step.fix_round + 1
    if next_round > MAX_FIX_ROUNDS[stage]:
        return Result(
            result="waiting_on_owner",
            reason=f"{reason}. {NO_FIX_ROUNDS_LEFT}",
            evidence={"problems": problems},
            in_short=in_short,
            commit_sha=commit,
            stage_if_approved=stage,
        )
    return Result(
        result="failed",
        reason=reason,
        evidence={"problems": problems},
        in_short=in_short,
        commit_sha=commit,
        next_job=NextJob(stage, next_round),
    )


def ask_owner(step: Step, answer: Answer) -> Result:
    """Stop for the owner. The stage runs again with their answer in its context."""
    return Result(
        result="waiting_on_owner",
        reason=answer.reason,
        evidence={"problems": answer.problems},
        in_short=answer.in_short,
        commit_sha=step.start_commit,
        stage_if_approved=step.stage,
    )


def block(step: Step, reason: str) -> Result:
    """Stop until something outside the story is repaired."""
    return Result(
        result="blocked",
        reason=reason,
        commit_sha=step.start_commit,
        stage_if_approved=step.stage,
    )
