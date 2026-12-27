"""Works through queued jobs one at a time and records how each one ended."""

import psycopg

from factory import ledger
from factory.checks import fetch_base, install
from factory.config import Config
from factory.drift import compare_with_git
from factory.processes import UnusableAnswer, stop_leftover_agent
from factory.stages import STAGES, answer_rejected_run
from factory.status_page import write_status_page
from factory.step import CannotContinue, RunRejected, Step, block
from factory.workspace import GitFailed, Workspace, find_commit


class RunnerNameTaken(Exception):
    """Another runner with this name is at work."""


def run_until_idle(connection: psycopg.Connection, config: Config) -> int:
    """Do every queued job and return how many were done."""
    take_runner_name(connection, config)
    fetch_base(config)
    # Before requeueing, because an interrupted job may be ahead of the ledger.
    compare_with_git(connection, config)
    ledger.requeue_interrupted_jobs(connection, config.runner_name)
    write_status_page(connection, config.status_page)
    done = 0
    while (job_id := ledger.claim_job(connection, config.runner_name)) is not None:
        write_status_page(connection, config.status_page)
        do_job(connection, config, job_id)
        write_status_page(connection, config.status_page)
        done += 1
    return done


def take_runner_name(connection: psycopg.Connection, config: Config) -> None:
    """Make sure this is the only runner, and that no old agent is still at work."""
    if not ledger.hold_runner_name(connection, config.runner_name):
        raise RunnerNameTaken(
            f'A runner named "{config.runner_name}" is already running.'
        )
    for process_file in config.worktrees.glob("*.agent.json"):
        stop_leftover_agent(process_file)


def do_job(connection: psycopg.Connection, config: Config, job_id: int) -> None:
    step = _start_step(connection, config, job_id)
    try:
        # This also throws away whatever a killed run left behind.
        step.workspace.reset(step.start_commit)
        install(config, step.workspace)
        result = STAGES[step.stage](step)
    except RunRejected as problem:
        result = answer_rejected_run(step, str(problem))
    except (CannotContinue, GitFailed, UnusableAnswer) as problem:
        result = block(step, str(problem))
    if step.workspace.path.exists():
        # Rejected work goes, so the branch always matches the ledger.
        step.workspace.reset(result.commit_sha)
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
        workspace=Workspace(config.repository, config.worktrees, f"story-{story_id}"),
        start_commit=context["commit_sha"]
        or find_commit(config.repository, config.base_ref),
    )
