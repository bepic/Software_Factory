"""Takes stories to their end in the ledger, with or without trouble on the way.

Each agent that does its work here costs $0.50 of the Claude plan. So a cost that is
counted by mistake shows up in every amount.

The reasons of stopped and unusable runs are worded as in src/factory/processes.py,
because the ledger keeps them that way.
"""

from dataclasses import dataclass
from decimal import Decimal

from test_open_step import claim
from test_story_path import STEPS, add_story

from factory import ledger
from factory.ledger import ClaudeLimit, NextJob, Result, Usage

AGENTS = {
    "architecture_check": "architect",
    "test_writing": "test_writer",
    "building": "lead",
    "reviewing": "reviewer",
    "architecture_record": "architect",
}
KEEPS_FIX_ROUND = ("reviewing", "demo", "merging")
AT_COST_LIMIT = "Spent $1.92, which reaches the cap of $1.90"
AT_TIME_LIMIT = "Stopped after 5400 seconds"
NO_ANSWER = "Exit code 1, answer missing. "


@dataclass(frozen=True)
class Run:
    """One start of an agent, with Claude's estimate or Copilot's charge for it."""

    outcome: str = "succeeded"
    reason: str | None = None
    estimate: str | None = None
    charge: str | None = None


GOOD_RUN = Run(estimate="0.50")


def start(factory, job_id, run):
    """Start the agent of a claimed job, and record what it costs."""
    job = factory.list_jobs()[-1]
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.runner, "agent", AGENTS[job["stage"]]),
        subject_id=job["story_id"],
        stage=job["stage"],
        tool="stand-in",
        model="none",
        billing="token_billed" if run.charge else "subscription",
        job_id=job_id,
    )
    usage = Usage(
        input_tokens=9,
        estimated_cost_usd=Decimal(run.estimate) if run.estimate else None,
        charged_cost_usd=Decimal(run.charge) if run.charge else None,
    )
    ledger.record_usage(factory.runner, run_id, usage)
    return run_id


def attempt(factory, result, *runs, reason="Because", evidence=None, **what_follows):
    """Do the queued job with these runs, and record how it ended."""
    job_id = claim(factory)
    run_id = None
    for run in runs:
        run_id = start(factory, job_id, run)
        ledger.finish_run(factory.runner, run_id, run.outcome, run.reason)
    outcome = Result(result, reason, evidence=evidence or {}, **what_follows)
    ledger.record_result(factory.runner, job_id, outcome, run_id)


def interrupt(factory, run):
    """Stop the runner during a run of the queued job."""
    start(factory, claim(factory), run)
    ledger.requeue_interrupted_jobs(factory.runner, "test runner")


def hit_claude_limit(factory, run):
    run_id = start(factory, claim(factory), run)
    limit = ClaudeLimit("five_hour", None)
    ledger.wait_for_limit(factory.runner, run_id, NO_ANSWER, limit)


def pass_until(factory, stage=None):
    """Pass every step before this one, or all that are left."""
    stages = list(STEPS)
    while (job := factory.list_jobs()[-1])["state"] == "queued":
        if job["stage"] == stage:
            return
        runs = [GOOD_RUN] if job["stage"] in AGENTS else []
        next_job = None
        if job["stage"] != stages[-1]:
            following = stages[stages.index(job["stage"]) + 1]
            fix_round = job["fix_round"] if following in KEEPS_FIX_ROUND else 0
            next_job = NextJob(following, fix_round)
        attempt(factory, "passed", *runs, next_job=next_job)


def send_build_back(factory):
    attempt(factory, "failed", GOOD_RUN, next_job=NextJob("building", 1))


def add_finished(factory, name, has_trouble=False):
    """Merge a new story. The factory sends its first build back if it has trouble."""
    add_story(factory, name)
    if has_trouble:
        pass_until(factory, "building")
        send_build_back(factory)
    pass_until(factory)


def add_blocked(factory, name):
    add_story(factory, name)
    attempt(factory, "blocked", stage_if_approved="architecture_check")
