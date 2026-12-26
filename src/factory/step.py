"""One job in progress, and the ways it can end other than by passing."""

from dataclasses import dataclass
from typing import Any

import psycopg

from factory.config import Config
from factory.ledger import NextJob, Result
from factory.workspace import Workspace

# How often each stage may be sent back before the owner is asked.
MAX_FIX_ROUNDS = {"test_writing": 1, "building": 2}


class CannotContinue(Exception):
    """Something outside the story is broken, so no agent can fix it."""


class RunRejected(Exception):
    """The agent hit a limit or changed something it may not change."""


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
    # The latest agent run, so the verdict can point to it.
    run_id: int | None = None

    def find_evidence(self, key: str) -> Any:
        """Return the newest evidence recorded under a key for this story."""
        for verdict in reversed(self.context["verdicts"]):
            if key in verdict["evidence"]:
                return verdict["evidence"][key]
        return None


def send_back(
    step: Step, stage: str, reason: str, problems: list[str], commit: str
) -> Result:
    """Give a writing stage another round, or ask the owner once they run out."""
    next_round = step.fix_round + 1
    if next_round > MAX_FIX_ROUNDS[stage]:
        return Result(
            result="waiting_on_owner",
            reason=f"{reason}. No fix rounds are left. Approve to try again.",
            evidence={"problems": problems},
            commit_sha=commit,
            stage_if_approved=stage,
        )
    return Result(
        result="failed",
        reason=reason,
        evidence={"problems": problems},
        commit_sha=commit,
        next_job=NextJob(stage, next_round),
    )


def ask_owner(step: Step, reason: str, problems: list[str]) -> Result:
    """Stop for the owner. The stage runs again with their answer in its context."""
    return Result(
        result="waiting_on_owner",
        reason=reason,
        evidence={"problems": problems},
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
