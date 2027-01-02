"""Runs the agent for a step and rejects work it wasn't allowed to do."""

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import psycopg

from factory import ledger
from factory.config import SETTINGS_PLACE, AgentSettings, Config
from factory.processes import (
    AgentCommand,
    Answer,
    ClaudeLimitReached,
    LimitReached,
    Listener,
    MissingAnswer,
    UnusableAnswer,
    environment_for_agents,
    parse_verdict,
    run_agent,
)
from factory.step import Interrupted, RunRejected, Step, StoppedAtLimit
from factory.workspace import LeftBranch, matches_any

ANSWER_ATTEMPTS = 2
ABOUT_UNFINISHED_WORK = (
    "An earlier run of this step was interrupted. These files are its unfinished "
    "work. Nobody has checked them, and a file can be half-written. Read each one. "
    "Keep what is right, and change or delete the rest."
)
ABOUT_REFUSED_TESTS = (
    "The factory refused these test files. They are in your folder again, exactly as "
    "they were refused. `problems` says what is wrong. Correct what causes it, and "
    "leave the rest as it is. The factory checks all of these files again."
)


@dataclass(frozen=True)
class Work:
    """What an agent left behind."""

    answer: Answer
    changes: list[str]


def ask_agent(step: Step, agent_name: str, **details: Any) -> Work:
    """Run an agent, giving it a second try if its answer makes no sense."""
    for attempt in range(1, ANSWER_ATTEMPTS + 1):
        task = step.context | details | _bring_back_files(step)
        try:
            return _run_once(step, agent_name, task)
        except UnusableAnswer:
            if attempt == ANSWER_ATTEMPTS:
                raise
            step.workspace.reset(step.start_commit)
    raise AssertionError("The last attempt either returns or raises.")


def _bring_back_files(step: Step) -> dict[str, Any]:
    """Put back what an earlier run left, and return what to tell the agent."""
    # A second try finds no unfinished files, because the first one took them.
    if files := step.workspace.bring_back_unfinished():
        return {"unfinished_work": {"about": ABOUT_UNFINISHED_WORK, "files": files}}
    if step.stage != "test_writing":
        return {}
    for verdict in reversed(step.context["verdicts"]):
        evidence = verdict["evidence"]
        # Missing if there was nothing to check, so that an older refusal counts.
        if "refused_commit" in evidence:
            refused = {
                "about": ABOUT_REFUSED_TESTS,
                "files": step.workspace.bring_back(evidence["refused_commit"]),
                "problems": evidence["problems"],
            }
            return {"refused_tests": refused}
    return {}


def _run_once(step: Step, agent_name: str, task: dict[str, Any]) -> Work:
    settings = step.config.agents[agent_name]
    step.run_id = ledger.start_run(
        step.connection,
        agent_id=ledger.find_entity(step.connection, "agent", agent_name),
        subject_id=step.story_id,
        stage=step.stage,
        job_id=step.job_id,
        tool=settings.tool,
        model=settings.model,
        billing=settings.billing,
    )
    try:
        answer = run_agent(
            describe_command(
                step.config,
                agent_name,
                step.workspace.path,
                step.workspace.process_file,
            ),
            task,
            parse_verdict,
            listen(step.connection, step.run_id),
        )
        changes = step.workspace.list_changes(step.start_commit)
        _refuse_forbidden_changes(changes, settings)
    except LimitReached as problem:
        ledger.finish_run(step.connection, step.run_id, "killed", str(problem))
        raise RunRejected(str(problem)) from problem
    except (RunRejected, LeftBranch) as problem:
        ledger.finish_run(step.connection, step.run_id, "failed", str(problem))
        raise RunRejected(str(problem)) from problem
    except ClaudeLimitReached as problem:
        # Recording the wait also closes this run.
        raise StoppedAtLimit(str(problem), problem.limit) from problem
    except UnusableAnswer as problem:
        if isinstance(problem, MissingAnswer) and step.clock.has_slept():
            # Putting the step back in the queue also closes this run.
            raise Interrupted(str(problem)) from problem
        ledger.finish_run(step.connection, step.run_id, "failed", str(problem))
        raise
    ledger.finish_run(step.connection, step.run_id, "succeeded")
    return Work(answer, changes)


def describe_command(
    config: Config, name: str, directory: Path, process_file: Path
) -> AgentCommand:
    settings = config.agents[name]
    environment = environment_for_agents(config.agent_user, settings.sign_in)
    # Opencode opens the folder named here rather than the one it is started in.
    environment["PWD"] = str(directory)
    if config.settings_file:
        environment[SETTINGS_PLACE] = config.settings_file
    return AgentCommand(
        command=settings.command,
        directory=directory,
        environment=environment,
        user=config.agent_user,
        time_limit_seconds=settings.time_limit_seconds,
        cost_cap_usd=settings.cost_cap_usd,
        process_file=process_file,
    )


def listen(connection: psycopg.Connection, run_id: int) -> Listener:
    """Store a run's usage, tool calls and allowance reports as they happen."""
    return Listener(
        on_usage=partial(ledger.record_usage, connection, run_id),
        on_tool_call=partial(ledger.record_tool_call, connection, run_id),
        on_allowance=partial(ledger.record_allowance, connection, run_id),
    )


def may_change(settings: AgentSettings, path: str) -> bool:
    return matches_any(path, settings.can_change) and not matches_any(
        path, settings.cannot_change
    )


def _refuse_forbidden_changes(changes: list[str], settings: AgentSettings) -> None:
    forbidden = [path for path in changes if not may_change(settings, path)]
    if forbidden:
        raise RunRejected(f"Changed files it may not change: {', '.join(forbidden)}")
