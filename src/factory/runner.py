"""Works through queued jobs one at a time and records how each one ended."""

import psycopg

from factory import ledger
from factory.checks import install
from factory.config import Config
from factory.processes import UnusableAnswer, stop_leftover_agent
from factory.stages import STAGES, answer_rejected_run
from factory.step import CannotContinue, RunRejected, Step, block
from factory.workspace import GitFailed, Workspace, find_commit


class RunnerNameTaken(Exception):
    """Another runner with this name is at work."""


def run_until_idle(connection: psycopg.Connection, config: Config) -> int:
    """Do every queued job and return how many were done."""
    name = config.runner_name
    if not ledger.hold_runner_name(connection, name):
        raise RunnerNameTaken(f'A runner named "{name}" is already running.')
    for process_file in config.worktrees.glob("*.agent.json"):
        stop_leftover_agent(process_file)
    ledger.requeue_interrupted_jobs(connection, name)
    done = 0
    while (job_id := ledger.claim_job(connection, name)) is not None:
        do_job(connection, config, job_id)
        done += 1
    return done


def do_job(connection: psycopg.Connection, config: Config, job_id: int) -> None:
    step = _start_step(connection, config, job_id)
    try:
        # This also throws away whatever a killed run left behind.
        step.workspace.reset(step.start_commit)
        install(step)
        result = STAGES[step.stage](step)
    except RunRejected as problem:
        result = answer_rejected_run(step, str(problem))
    except (CannotContinue, GitFailed, UnusableAnswer) as problem:
        result = block(step, str(problem))
    ledger.record_result(connection, job_id, result, step.run_id)


def _start_step(connection: psycopg.Connection, config: Config, job_id: int) -> Step:
    context = ledger.read_job_context(connection, job_id)
    story_id = context["story_id"]
    return Step(
        connection=connection,
        config=config,
        job_id=job_id,
        stage=context["stage"],
        fix_round=context["fix_round"],
        story_id=story_id,
        context=context,
        workspace=Workspace(config.repository, config.worktrees, story_id),
        start_commit=context["commit_sha"]
        or find_commit(config.repository, config.base_ref),
    )
