"""Works through queued jobs one at a time and records how each one ended."""

from functools import partial

import psycopg

from factory import ledger
from factory.agent_runs import may_change
from factory.checks import fetch_base, install, open_workspace
from factory.clock import AwakeClock
from factory.config import Config
from factory.drift import compare_with_git
from factory.interruptions import MOST_INTERRUPTIONS, describe_giving_up
from factory.ledger import Result
from factory.processes import UnusableAnswer, stop_leftover_agent
from factory.project_repository import fetch_project_repository
from factory.stages import STAGES, answer_rejected_run
from factory.status_page import write_status_page
from factory.step import (
    CannotContinue,
    Interrupted,
    RunRejected,
    Step,
    StoppedAtLimit,
    block,
)
from factory.workspace import GitFailed, find_commit, remove_leftover_locks

# Whose unfinished files are kept. The other agents only read.
WRITERS = {"test_writing": "test_writer", "building": "lead"}


class RunnerNameTaken(Exception):
    """Another runner with this name is at work."""


def run_until_idle(
    connection: psycopg.Connection, config: Config, is_fetched: bool = False
) -> int:
    """Do each queued job of the project, up to a Claude limit, and count them."""
    take_runner_name(connection, config)
    # Another fetch could bring code that nobody has checked.
    if not is_fetched:
        fetch_base(config)
    # Before requeueing, because an interrupted job may be ahead of the ledger.
    compare_with_git(connection, config)
    ledger.requeue_interrupted_jobs(connection, config.runner_name, config.project)
    write_status_page(connection, config.status_page)
    done = 0
    while (job_id := _claim_next_job(connection, config, is_fetched)) is not None:
        write_status_page(connection, config.status_page)
        try:
            done += do_job(connection, config, job_id)
        except StoppedAtLimit:
            done += _ask_after_too_many_interruptions(connection, config, job_id)
            write_status_page(connection, config.status_page)
            # Any other step would run into the same limit.
            break
        write_status_page(connection, config.status_page)
    return done


def _claim_next_job(
    connection: psycopg.Connection, config: Config, is_fetched: bool
) -> int | None:
    """Claim the next job, with the newest main if its story has not begun."""
    # A refused repo undoes the claim, so that it never counts as an interruption.
    with connection.transaction():
        job_id = _claim_job(connection, config)
        if is_fetched and job_id is not None:
            context = ledger.read_job_context(connection, job_id)
            # Every result is recorded with a commit, also a question or a block.
            if context["commit_sha"] is None:
                fetch_project_repository(connection, config, into_work_folder=False)
    return job_id


def _claim_job(
    connection: psycopg.Connection, config: Config, job_id: int | None = None
) -> int | None:
    return ledger.claim_job(connection, config.runner_name, job_id, config.project)


def _ask_after_too_many_interruptions(
    connection: psycopg.Connection, config: Config, job_id: int
) -> bool:
    """Ask the owner now rather than after the wait. False if there is no need."""
    if ledger.read_interruptions(connection, job_id).count < MOST_INTERRUPTIONS:
        return False
    _claim_job(connection, config, job_id)
    return do_job(connection, config, job_id)


def take_runner_name(connection: psycopg.Connection, config: Config) -> None:
    """Make sure this is the only runner, and that no old agent is still at work."""
    if not ledger.hold_runner_name(connection, config.runner_name):
        raise RunnerNameTaken(
            f'A runner named "{config.runner_name}" is already running.'
        )
    for process_file in config.worktrees.glob("*.agent.json"):
        stop_leftover_agent(process_file, config.agent_user)
    # The fetch of a planner at work would break without its locks.
    with ledger.take_fetch_turn(connection, config.project):
        remove_leftover_locks(config.repository)


def do_job(connection: psycopg.Connection, config: Config, job_id: int) -> bool:
    """Do a job and record its result. False if a sleep put it back in the queue."""
    interruptions = ledger.read_interruptions(connection, job_id)
    with AwakeClock() as clock:
        step = _start_step(connection, config, job_id, clock)
        if interruptions.count >= MOST_INTERRUPTIONS:
            result = block(step, describe_giving_up(interruptions.count))
        else:
            try:
                result = _work_on(step, interruptions.may_keep_files)
            except Interrupted:
                ledger.requeue_interrupted_jobs(
                    connection, config.runner_name, config.project
                )
                return False
            except StoppedAtLimit as stop:
                ledger.wait_for_limit(connection, step.run_id, str(stop), stop.limit)
                raise
    if "problems" in result.evidence:
        # The work was refused, or the agent stopped with a question.
        step.workspace.replace_unfinished(step.start_commit)
    if step.workspace.path.exists():
        # Rejected work goes, so the branch always matches the ledger.
        step.workspace.reset(result.commit_sha)
    ledger.record_result(connection, job_id, result, step.run_id)
    step.workspace.forget_unfinished()
    return True


def _work_on(step: Step, may_keep_files: bool) -> Result:
    try:
        _prepare_workspace(step, may_keep_files)
        install(step.config, step.workspace)
        return STAGES[step.stage](step)
    except RunRejected as problem:
        result = answer_rejected_run(step, str(problem))
    except (CannotContinue, GitFailed, UnusableAnswer) as problem:
        result = block(step, str(problem))
    if result.result == "blocked" and step.clock.has_slept():
        raise Interrupted(result.reason)
    return result


def _prepare_workspace(step: Step, may_keep_files: bool) -> None:
    """Undo what an earlier run left behind, but first store what may stay."""
    writer = WRITERS.get(step.stage)
    if writer and may_keep_files:
        is_allowed = partial(may_change, step.config.agents[writer])
        step.workspace.set_aside_unfinished(step.start_commit, is_allowed)
    else:
        step.workspace.forget_unfinished()
    step.workspace.reset(step.start_commit)


def _start_step(
    connection: psycopg.Connection, config: Config, job_id: int, clock: AwakeClock
) -> Step:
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
        workspace=open_workspace(config, f"story-{story_id}"),
        start_commit=context["commit_sha"]
        or find_commit(config.repository, config.base_ref),
        clock=clock,
    )
