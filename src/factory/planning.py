"""A conversation with the planner that ends in proposals for the owner."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import psycopg

from factory import ledger
from factory.agent_runs import describe_command, listen
from factory.config import Config
from factory.ledger import Draft, NotInLedger
from factory.processes import LimitReached, UnusableAnswer, run_agent
from factory.project_repository import RepositoryRefused
from factory.story_parts import find_unusable_parts
from factory.workspace import find_commit, list_changed_files

PLANNED_KINDS = ("goal", "epic", "story")
DRAFT_FIELDS = {"kind", "name", "reason", "body", "part_of", "built_on"}
CODE_CHANGED = (
    "The code in your folder changed since your last turn. These files are different "
    "now. Read them again before you rely on them."
)
NOT_GIVEN = "The planner didn't get your message. Send it again when this is solved."


@dataclass(frozen=True)
class Plan:
    """What the planner says in one turn, and what it proposes."""

    say: str
    proposals: list[dict[str, Any]]
    session: str


def hold_conversation(
    runner: psycopg.Connection,
    agent: psycopg.Connection,
    config: Config,
    workstream: str,
    ask: Callable[[], str | None],
    show: Callable[[str], None],
    fetch: Callable[[], bool] = lambda: False,
) -> None:
    """Pass messages between the owner and the planner until the owner stops.

    Before each one, fetch brings the newest main, or returns False if it doesn't.
    """
    project = ledger.find_project_of(runner, "workstream", workstream)
    run_id = _start_run(runner, config, workstream)
    process_file = config.worktrees / f"planning-{run_id}.json"
    process_file.parent.mkdir(parents=True, exist_ok=True)
    command = describe_command(config, "planner", config.repository, process_file)
    task: dict[str, Any] = {
        "session": None,
        "workstream": workstream,
        "approved": ledger.list_approved(agent, project),
        "unfinished_stories": ledger.list_unfinished_stories(agent, project),
    }
    is_waiting = True
    try:
        for message in _read_messages(config, ask, show, fetch):
            is_waiting = False
            task |= message
            plan = run_agent(command, task, parse_plan, listen(runner, run_id))
            show(plan.say)
            results = [
                _submit(agent, run_id, project, value) for value in plan.proposals
            ]
            for result in results:
                show(result)
            # The session remembers the rest, so later turns stay short.
            task = {"session": plan.session, "proposal_results": results}
            is_waiting = True
    except LimitReached as problem:
        ledger.finish_run(runner, run_id, "killed", str(problem))
        show(f"The planner was stopped. {problem}")
    except UnusableAnswer as problem:
        ledger.finish_run(runner, run_id, "failed", str(problem))
        show(f"The planner failed. {problem}")
    except BaseException as problem:
        # Ctrl-C included, so that the run never looks as if it's still going.
        _record_stop(runner, run_id, is_waiting, type(problem).__name__)
        raise
    else:
        ledger.finish_run(runner, run_id, "succeeded")


def _start_run(runner: psycopg.Connection, config: Config, workstream: str) -> int:
    settings = config.agents["planner"]
    return ledger.start_run(
        runner,
        agent_id=ledger.find_entity(runner, "agent", "planner"),
        subject_id=ledger.find_entity(runner, "workstream", workstream),
        stage="planning",
        tool=settings.tool,
        model=settings.model,
        billing=settings.billing,
    )


def _read_messages(
    config: Config,
    ask: Callable[[], str | None],
    show: Callable[[str], None],
    fetch: Callable[[], bool],
) -> Iterator[dict[str, Any]]:
    """Give each message for the planner's task, with the files that changed."""
    known_commit = None
    while (message := ask()) is not None:
        try:
            # Not the stored main, which a run can make newer than the files here.
            commit = find_commit(config.repository, "HEAD") if fetch() else None
        except RepositoryRefused as refusal:
            show(f"{refusal}\n{NOT_GIVEN}")
            continue
        given: dict[str, Any] = {"message": message}
        if known_commit and commit:
            files = list_changed_files(config.repository, known_commit, commit)
            if files:
                given["changed_files"] = {"about": CODE_CHANGED, "files": files}
        known_commit = commit
        yield given


def _record_stop(
    runner: psycopg.Connection, run_id: int, is_waiting: bool, reason: str
) -> None:
    if is_waiting:
        # Every turn was finished, so none of the cost was lost.
        ledger.finish_run(runner, run_id, "succeeded")
    else:
        ledger.finish_run(runner, run_id, "killed", reason)


def parse_plan(value: Any) -> Plan:
    match value:
        case {
            "say": str(say),
            "proposals": list(proposals),
            "session": str(session),
            **others,
        } if not others and all(map(_is_draft, proposals)):
            return Plan(say, proposals, session)
    raise UnusableAnswer(f"Unknown plan: {value}")


def _is_draft(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == DRAFT_FIELDS
        and value["kind"] in PLANNED_KINDS
        and isinstance(value["body"], dict)
        and isinstance(value["built_on"], list)
        and all(map(_is_entity, value["built_on"]))
        and (value["part_of"] is None or _is_entity(value["part_of"]))
    )


def _is_entity(value: Any) -> bool:
    return isinstance(value, dict) and value.keys() == {"kind", "name"}


def _submit(
    agent: psycopg.Connection, run_id: int, project: str, value: dict[str, Any]
) -> str:
    """Store one proposal, or say what is wrong with it so the planner can fix it."""
    title = f'{value["kind"]} "{value["name"]}"'
    unfinished = ledger.list_unfinished_stories(agent, project)
    if value["kind"] == "story" and unfinished:
        return f"Refused {title}: {', '.join(unfinished)} must be finished first."
    problems = find_unusable_parts(value["body"]) if value["kind"] == "story" else []
    if problems:
        return f"Refused {title}: {'; '.join(problems)}."
    try:
        sources = [
            ledger.find_current_version(agent, ledger.find_entity(agent, **entity))
            for entity in value["built_on"]
        ]
        parent = value["part_of"]
        draft = Draft(
            kind=value["kind"],
            name=value["name"],
            body=value["body"],
            reason=value["reason"],
            source_version_ids=sources,
            part_of_id=ledger.find_entity(agent, **parent) if parent else None,
        )
        proposal_id = ledger.propose(agent, run_id, draft)
    except (NotInLedger, psycopg.Error) as problem:
        return f"Refused {title}: {problem}"
    return f"Proposal {proposal_id} is waiting for your approval: {title}"
