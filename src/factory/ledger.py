"""The ledger's operations. The rules live in the database functions they call."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from factory.config import FACTORY_PROJECT
from factory.notes import clean_notes
from factory.story_parts import remove_owner_parts

# What requeue_interrupted_jobs in the database writes on a run that it closes.
RUN_WAS_INTERRUPTED = "The runner stopped during this run"

# A flag holds a mismatch with git, or a problem with the project's repo. Only the
# words of its text tell which, so these can't change.
REPO_OPENING = 'The repo of "'
UNUSABLE = "can't be used yet."
NOT_REACHED = "It can't be reached."
GIT_SAID = 'Git said: "'
# Parts of queries that call the table of flags "flag".
IS_ABOUT_REPO = (
    f"(flag.story_id is null and starts_with(flag.detail, $${REPO_OPENING}$$))"
)
# Empty for a mismatch, and for a problem that doesn't go away by itself.
NEXT_TRY_AT = (
    f"(case when {IS_ABOUT_REPO} "
    f"and flag.detail ~ $${UNUSABLE} ({NOT_REACHED}|{GIT_SAID})$$ "
    "then flag.last_found_at + interval '30 minutes' end)"
)


class NotInLedger(Exception):
    """The ledger has nothing by that id or name."""


@dataclass(frozen=True)
class Draft:
    """What a proposal would create, or change if the name already exists."""

    kind: str
    name: str
    body: dict[str, Any]
    reason: str
    source_version_ids: Sequence[int] = ()
    part_of_id: int | None = None


@dataclass(frozen=True)
class Usage:
    """What a run consumed. None means the tool did not report it."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    estimated_cost_usd: Decimal | None = None
    charged_cost_usd: Decimal | None = None
    usage_limit_hit: str | None = None


@dataclass(frozen=True)
class ClaudeLimit:
    """What Claude said about a limit that it refused to work past."""

    kind: str | None
    # In seconds since 1970.
    resets_at: float | None


@dataclass(frozen=True)
class AllowanceReport:
    """How full Claude said the allowance is. None means that it left that part out."""

    # The used amounts are shares: 0.07 means 7%.
    five_hour_used: float | None
    five_hour_resets_at: datetime | None
    seven_day_used: float | None
    seven_day_resets_at: datetime | None


@dataclass(frozen=True)
class ToolCall:
    """One use of a tool during a run."""

    tool: str
    target: str
    result_characters: int
    failed: bool


@dataclass(frozen=True)
class Interruptions:
    """How often a job was interrupted, and whether its last run did nothing wrong."""

    count: int
    may_keep_files: bool


@dataclass(frozen=True)
class NextJob:
    """The stage a story moves to after a result."""

    stage: str
    fix_round: int


@dataclass(frozen=True)
class Result:
    """How a job ended, and where the story goes from here."""

    result: str
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)
    # What the agent said about its work. The owner reads it, later agents don't.
    explanation: str | None = None
    # The agent's sentence for the owner, if its own judgment decided the result.
    in_short: str | None = None
    # What the agent listed about accepted work. The owner reads it, later agents don't.
    notes: list[str] = field(default_factory=list)
    commit_sha: str | None = None
    next_job: NextJob | None = None
    stage_if_approved: str | None = None
    stage_if_declined: str | None = None


def connect(address: str) -> psycopg.Connection:
    # Each operation is one database function call, so each commits by itself.
    return psycopg.connect(address, autocommit=True)


def register_entity(connection: psycopg.Connection, kind: str, name: str) -> int:
    return _call(connection, "register_entity", kind=kind, name=name)


def add_project(connection: psycopg.Connection, name: str) -> None:
    """Add a project, and a workstream with the same name in it."""
    _call(connection, "add_project", name=name)


def remove_project(connection: psycopg.Connection, name: str) -> None:
    """Delete a project that was never used."""
    _call(connection, "remove_project", name=name)


def propose(connection: psycopg.Connection, run_id: int, draft: Draft) -> int:
    return _call(connection, "propose", run_id=run_id, **_draft_arguments(draft))


def propose_as_person(
    connection: psycopg.Connection, person_id: int, draft: Draft
) -> int:
    return _call(
        connection, "propose_as_person", person_id=person_id, **_draft_arguments(draft)
    )


def approve_proposal(
    connection: psycopg.Connection, proposal_id: int, person_id: int
) -> int:
    """Approve a proposal and return the id of the version it created."""
    return _call(
        connection, "approve_proposal", proposal_id=proposal_id, person_id=person_id
    )


def reject_proposal(
    connection: psycopg.Connection, proposal_id: int, person_id: int, reason: str
) -> None:
    _call(
        connection,
        "reject_proposal",
        proposal_id=proposal_id,
        person_id=person_id,
        reason=reason,
    )


def decide(
    connection: psycopg.Connection,
    item: str,
    person_id: int,
    approved: bool,
    reason: str | None = None,
) -> None:
    """Approve or decline anything that waits: p12, j7, e3 or r2 on the status page."""
    _call(
        connection,
        "decide",
        item=item,
        person_id=person_id,
        approved=approved,
        reason=reason,
    )


def approve_row(
    connection: psycopg.Connection, items: list[str], person_id: int
) -> list[str]:
    """Approve new stories, to be built in this order. Returns their names."""
    return _call(connection, "approve_row", items=items, person_id=person_id)


def is_waiting_about_size(connection: psycopg.Connection, item: str) -> bool:
    """Tell whether an item is a question about size that has no answer yet."""
    rows = read_rows(
        connection,
        "select job.id from factory.job "
        "join factory.verdict on verdict.job_id = job.id "
        "where 'j' || job.id = %s and job.state = 'waiting_on_owner' "
        "and verdict.evidence ? 'asked_about_size'",
        [item],
    )
    return rows != []


def add_example_outcome(
    connection: psycopg.Connection, epic_id: int, person_id: int, outcome: str
) -> int:
    return _call(
        connection,
        "add_example_outcome",
        epic_id=epic_id,
        person_id=person_id,
        outcome=outcome,
    )


def write_note(
    connection: psycopg.Connection, run_id: int, entity_id: int, body: str
) -> int:
    return _call(
        connection, "write_note", run_id=run_id, entity_id=entity_id, body=body
    )


def claim_job(
    connection: psycopg.Connection,
    claimed_by: str,
    job_id: int | None = None,
    project: str | None = None,
) -> int | None:
    """Claim this job of a project, or else its oldest that can start.

    None if there is none. The project can be left out if it is the only one.
    """
    return _call(
        connection, "claim_job", claimed_by=claimed_by, job_id=job_id, project=project
    )


def read_job_context(connection: psycopg.Connection, job_id: int) -> dict[str, Any]:
    context = _call(connection, "job_context", job_id=job_id)
    if context is None:
        raise NotInLedger(f"Job {job_id} does not exist.")
    context["story"] = remove_owner_parts(context["story"])
    for verdict in context["verdicts"]:
        # An agent's kind words about its own work must not sway a later agent.
        verdict["evidence"].pop("in_short", None)
        verdict["evidence"].pop("notes", None)
    return context


def start_run(
    connection: psycopg.Connection,
    *,
    agent_id: int,
    subject_id: int,
    stage: str,
    tool: str,
    model: str,
    billing: str,
    job_id: int | None = None,
) -> int:
    """Record that an agent started. Planning runs have a subject but no job."""
    return _call(
        connection,
        "start_run",
        agent_id=agent_id,
        subject_id=subject_id,
        stage=stage,
        job_id=job_id,
        tool=tool,
        model=model,
        billing=billing,
    )


def record_usage(connection: psycopg.Connection, run_id: int, usage: Usage) -> None:
    """Replace what a run has used so far. The figures are totals, not additions."""
    _call(connection, "record_usage", run_id=run_id, **asdict(usage))


def record_tool_call(
    connection: psycopg.Connection, run_id: int, call: ToolCall
) -> None:
    _call(connection, "record_tool_call", run_id=run_id, **asdict(call))


def record_allowance(
    connection: psycopg.Connection, run_id: int, report: AllowanceReport
) -> None:
    _call(connection, "record_allowance", run_id=run_id, **asdict(report))


def finish_run(
    connection: psycopg.Connection,
    run_id: int,
    outcome: str,
    failure_reason: str | None = None,
) -> None:
    _call(
        connection,
        "finish_run",
        run_id=run_id,
        outcome=outcome,
        failure_reason=failure_reason,
    )


def record_result(
    connection: psycopg.Connection, job_id: int, result: Result, run_id: int | None
) -> int | None:
    """Close a claimed job and return the id of the next one, if there is one."""
    next_job = result.next_job
    for_owner = {"in_short": result.in_short, "notes": clean_notes(result.notes)}
    given = {name: value for name, value in for_owner.items() if value}
    return _call(
        connection,
        "record_result",
        job_id=job_id,
        run_id=run_id,
        result=result.result,
        reason=result.reason,
        evidence=Jsonb(result.evidence | given),
        explanation=result.explanation,
        commit_sha=result.commit_sha,
        next_stage=next_job.stage if next_job else None,
        next_fix_round=next_job.fix_round if next_job else None,
        stage_if_approved=result.stage_if_approved,
        stage_if_declined=result.stage_if_declined,
    )


def answer_job(
    connection: psycopg.Connection,
    job_id: int,
    person_id: int,
    approved: bool,
    reason: str,
) -> int | None:
    """Answer a job that stopped for the owner. Returns the next job, if any."""
    return _call(
        connection,
        "answer_job",
        job_id=job_id,
        person_id=person_id,
        approved=approved,
        reason=reason,
    )


def hold_runner_name(connection: psycopg.Connection, name: str) -> bool:
    """Reserve a runner name until this connection closes. False if it is taken."""
    query = "select pg_try_advisory_lock(hashtext('factory runner'), hashtext(%s))"
    return connection.execute(query, [name]).fetchone()[0]


@contextmanager
def take_fetch_turn(connection: psycopg.Connection, project: str) -> Iterator[None]:
    """Wait until no other command fetches for this project, and make others wait."""
    query = "select pg_advisory_xact_lock(hashtext('factory fetch'), hashtext(%s))"
    with connection.transaction():
        connection.execute(query, [project])
        yield


def is_runner_on(connection: psycopg.Connection) -> bool:
    """Say whether any runner holds its name. This doesn't take one."""
    query = """
    select exists (
        select from pg_locks
        where locktype = 'advisory' and granted
            and database = (select oid from pg_database
                            where datname = current_database())
            and classid = (hashtext('factory runner')::bigint & 4294967295)::oid
    )
    """
    return connection.execute(query).fetchone()[0]


def list_factory_changes(connection: psycopg.Connection) -> list[dict[str, Any]]:
    """List the recorded changes to the factory itself, newest first."""
    return read_rows(
        connection, "select * from factory.factory_change order by id desc"
    )


def record_factory_change(
    connection: psycopg.Connection,
    fingerprint: str,
    commit_sha: str | None,
    name: str | None,
) -> None:
    _call(
        connection,
        "record_factory_change",
        fingerprint=fingerprint,
        commit_sha=commit_sha,
        name=name,
    )


def list_first_commits(connection: psycopg.Connection) -> dict[str, str]:
    """Return the first commit of each project's repo, as far as it is remembered."""
    rows = connection.execute(
        "select project.name, first_commit from factory.project_repository known "
        "join factory.entity project on project.id = known.project_id "
        "where known.forgotten_at is null"
    ).fetchall()
    return dict(rows)


def has_only_forgotten_repositories(
    connection: psycopg.Connection, project: str
) -> bool:
    """Say whether a project had a repo, but has none now."""
    query = (
        "select count(*) > 0 and bool_and(known.forgotten_at is not null) "
        "from factory.project_repository known "
        "join factory.entity project on project.id = known.project_id "
        "where project.name = %s"
    )
    return connection.execute(query, [project]).fetchone()[0]


def remember_repository(
    connection: psycopg.Connection, project: str, first_commit: str
) -> None:
    _call(connection, "remember_repository", project=project, first_commit=first_commit)


def forget_repository(connection: psycopg.Connection, project: str) -> None:
    """Untie a project from its repo, which stays in the ledger as a forgotten one."""
    _call(connection, "forget_repository", project=project)


def requeue_interrupted_jobs(
    connection: psycopg.Connection, claimed_by: str, project: str | None = None
) -> list[int]:
    """Put back a project's jobs a stopped runner left claimed. Hold its name first."""
    return _call(
        connection, "requeue_interrupted_jobs", claimed_by=claimed_by, project=project
    )


def wait_for_limit(
    connection: psycopg.Connection, run_id: int, reason: str, limit: ClaudeLimit
) -> None:
    """Record a Claude limit, and put the step that it stopped back in the queue."""
    _call(
        connection,
        "wait_for_limit",
        run_id=run_id,
        failure_reason=reason,
        **asdict(limit),
    )


def find_wait(connection: psycopg.Connection) -> dict[str, Any] | None:
    """Return the Claude limit that the factory waits for now, if there is one."""
    rows = read_rows(
        connection,
        "select * from (select * from factory.limit_wait order by id desc limit 1) "
        "wait where next_try_at > now() "
        # A start by hand can show that Claude works again before that time.
        "and not exists (select from factory.run where run.id > wait.run_id "
        "and billing = 'subscription' and outcome = 'succeeded')",
    )
    return rows[0] if rows else None


def _list_requeuings(job_id: str) -> str:
    """Return the query for each time that a claimed job went back into the queue."""
    return (
        f"select from factory.job_event where job_id = {job_id} "
        "and from_state = 'claimed' and to_state = 'queued'"
    )


def count_interruptions(job_id: str) -> str:
    """Return the query that counts how often a job was interrupted.

    A Claude limit that stopped an agent before it used any tokens doesn't count.
    """
    return _count_requeuings_except(
        job_id,
        "coalesce(input_tokens, 0) + coalesce(output_tokens, 0) "
        "+ coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0) = 0",
    )


def count_restarts(job_id: str) -> str:
    """Return the query that counts interruptions other than a Claude limit."""
    return _count_requeuings_except(job_id, "true")


def _count_requeuings_except(job_id: str, limited_run: str) -> str:
    """Leave out each Claude limit whose run matches this condition."""
    return (
        f"((select count(*) from ({_list_requeuings(job_id)}) requeuing) - "
        "(select count(*) from factory.limit_wait "
        "join factory.run limited on limited.id = limit_wait.run_id "
        f"where limited.job_id = {job_id} and {limited_run}))"
    )


def read_interruptions(connection: psycopg.Connection, job_id: int) -> Interruptions:
    [row] = read_rows(
        connection,
        f"select {count_interruptions('job.id')} as count, coalesce(("
        "select outcome = 'succeeded' or failure_reason = %s or exists ("
        "select from factory.limit_wait where run_id = run.id) from factory.run "
        "where job_id = job.id order by id desc limit 1), false) as may_keep_files "
        "from factory.job where id = %s",
        [RUN_WAS_INTERRUPTED, job_id],
    )
    return Interruptions(**row)


def find_work(connection: psycopg.Connection, claimed_by: str) -> dict[str, Any] | None:
    """Return the stage and story that a runner with this name would do first.

    Factory comes first, then the other projects by name. Work of a project whose repo
    can't be used comes last, and isn't ready.
    """
    rows = read_rows(
        connection,
        "select job.stage, story.name, project.name as project, not exists ("
        "select from factory.drift_flag flag "
        "where flag.project_id = project.id and flag.resolved_at is null "
        f"and {IS_ABOUT_REPO} and coalesce({NEXT_TRY_AT} > now(), true)) as is_ready "
        "from factory.job "
        "join factory.entity story on story.id = job.story_id "
        "join factory.entity project on project.id = story.project_id "
        "where (job.state = 'claimed' and job.claimed_by = %s) "
        "or (job.state = 'queued' "
        "and job.story_id not in (select story_id from factory.held_back_story) and ("
        f"exists ({_list_requeuings('job.id')}) or not exists ("
        "select from factory.drift_flag flag "
        "where flag.story_id = job.story_id and flag.resolved_at is null))) "
        "order by is_ready desc, project.name <> %s, project.name, job.id limit 1",
        [claimed_by, FACTORY_PROJECT],
    )
    return rows[0] if rows else None


def find_entity(connection: psycopg.Connection, kind: str, name: str) -> int:
    row = connection.execute(
        "select id from factory.entity where kind = %s and name = %s", [kind, name]
    ).fetchone()
    if row is None:
        raise NotInLedger(f'The ledger has no {kind} named "{name}".')
    return row[0]


def find_current_version(connection: psycopg.Connection, entity_id: int) -> int:
    row = connection.execute(
        "select id from factory.entity_version where entity_id = %s "
        "order by number desc limit 1",
        [entity_id],
    ).fetchone()
    if row is None:
        raise NotInLedger(f"Entity {entity_id} has no approved version.")
    return row[0]


def find_project_of(connection: psycopg.Connection, kind: str, name: str) -> str:
    """Return the name of the project that this piece of work belongs to."""
    [row] = read_rows(
        connection,
        "select project.name from factory.entity work "
        "join factory.entity project on project.id = work.project_id "
        "where work.id = %s",
        [find_entity(connection, kind, name)],
    )
    return row["name"]


def list_approved(connection: psycopg.Connection, project: str) -> list[dict[str, Any]]:
    """List what is approved now in a project, oldest first, without old versions."""
    return read_rows(
        connection,
        "select distinct on (entity.id) entity.kind, entity.name, version.body "
        "from factory.entity "
        "join factory.entity_version version on version.entity_id = entity.id "
        "join factory.entity project on project.id = entity.project_id "
        "where project.name = %s order by entity.id, version.number desc",
        [project],
    )


def list_unfinished_stories(connection: psycopg.Connection, project: str) -> list[str]:
    rows = connection.execute(
        "select distinct story.name from factory.job "
        "join factory.entity story on story.id = job.story_id "
        "join factory.entity project on project.id = story.project_id "
        "where job.state not in ('passed', 'failed') and project.name = %s "
        "order by story.name",
        [project],
    ).fetchall()
    return [name for (name,) in rows]


def find_only_person(connection: psycopg.Connection) -> int:
    rows = connection.execute(
        "select id from factory.entity where kind = 'person'"
    ).fetchall()
    if len(rows) != 1:
        raise NotInLedger(
            f"The ledger has {len(rows)} people, and needs exactly one to approve. "
            "Add yourself with factory register person."
        )
    return rows[0][0]


def mark_viewed(connection: psycopg.Connection, person_id: int) -> None:
    _call(connection, "mark_viewed", person_id=person_id)


def list_story_states(
    connection: psycopg.Connection, project: str
) -> list[dict[str, Any]]:
    """List where each story of a project is, with the newest commit recorded for it."""
    return read_rows(
        connection,
        "select state.*, "
        "(select commit_sha from factory.job where job.story_id = state.story_id "
        " and commit_sha is not null order by id desc limit 1) as commit_sha, "
        "state.stage in ('merging', 'architecture_record') as merging, "
        # A queued job has only been claimed before if it was put back.
        "state.state = 'claimed' or (state.state = 'queued' and "
        f"exists ({_list_requeuings('state.job_id')})) as in_progress, "
        # No repo is forgotten while a story is unfinished.
        "exists (select from factory.project_repository known "
        " where known.project_id = project.id and known.forgotten_at > "
        " (select max(event.happened_at) from factory.job_event event "
        "  join factory.job on job.id = event.job_id "
        "  where job.story_id = state.story_id)) as is_in_forgotten_repo "
        "from factory.story_state state "
        "join factory.entity story on story.id = state.story_id "
        "join factory.entity project on project.id = story.project_id "
        "where project.name = %s order by state.story_id",
        [project],
    )


def has_passed_on_github(connection: psycopg.Connection, commit: str) -> bool:
    """Say whether GitHub's checks passed for a story's commit."""
    rows = read_rows(
        connection,
        "select from factory.job join factory.verdict on verdict.job_id = job.id "
        "where job.stage = 'demo' and job.commit_sha = %s "
        # Recorded only once the checks have passed. An owner's yes has no evidence.
        "and verdict.evidence ? 'pull_request'",
        [commit],
    )
    return rows != []


def is_tried_with_row(connection: psycopg.Connection, story_id: int) -> bool:
    """Say whether the owner tries a story at the end of its row, not at its demo."""
    rows = read_rows(
        connection,
        "select from factory.row_place where story_id = %s and not stops_at_demo",
        [story_id],
    )
    return rows != []


def list_reviews(connection: psycopg.Connection, story_id: int) -> list[dict[str, Any]]:
    """List what the runner recorded after the reviewer ran, newest first."""
    return read_rows(
        connection,
        "select job.commit_sha, verdict.result, verdict.reason, verdict.evidence "
        "from factory.job join factory.verdict on verdict.job_id = job.id "
        "where job.story_id = %s and job.stage = 'reviewing' "
        # Without a run it is an owner's answer, or the handover of their change.
        "and verdict.run_id is not null order by verdict.id desc",
        [story_id],
    )


def list_mismatches(
    connection: psycopg.Connection, project: str
) -> list[dict[str, Any]]:
    """List the open mismatches between git and the stories of a project."""
    return read_rows(
        connection,
        "select flag.story_id, flag.detail from factory.drift_flag flag "
        "join factory.entity project on project.id = flag.project_id "
        "where project.name = %s and flag.resolved_at is null "
        f"and not {IS_ABOUT_REPO} order by flag.id",
        [project],
    )


def record_drift(
    connection: psycopg.Connection,
    found: list[dict[str, Any]],
    project: str | None = None,
) -> None:
    """Replace the open flags of a project with what was found now."""
    _call(connection, "record_drift", found=Jsonb(found), project=project)


def list_examples(connection: psycopg.Connection, epic_id: int) -> list[dict[str, Any]]:
    return read_rows(
        connection,
        "select * from factory.example_outcome where epic_id = %s order by id",
        [epic_id],
    )


def find_example(connection: psycopg.Connection, item: str) -> dict[str, Any]:
    rows = read_rows(
        connection,
        "select * from factory.example_outcome where 'e' || id = %s",
        [item],
    )
    if not rows:
        raise NotInLedger(f"The ledger has no example {item}.")
    return rows[0]


def store_example_test(
    connection: psycopg.Connection, outcome_id: int, run_id: int, test: str
) -> None:
    _call(
        connection,
        "store_example_test",
        outcome_id=outcome_id,
        run_id=run_id,
        test=test,
    )


def record_example_result(
    connection: psycopg.Connection,
    outcome_id: int,
    commit: str,
    passed: bool,
    result: str,
) -> None:
    _call(
        connection,
        "record_example_result",
        outcome_id=outcome_id,
        commit=commit,
        passed=passed,
        result=result,
    )


def read_rows(
    connection: psycopg.Connection, query: str, arguments: Sequence[Any] = ()
) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, arguments).fetchall()


def _draft_arguments(draft: Draft) -> dict[str, Any]:
    return {
        "kind": draft.kind,
        "name": draft.name,
        "body": Jsonb(draft.body),
        "reason": draft.reason,
        "source_version_ids": list(draft.source_version_ids),
        "part_of_id": draft.part_of_id,
    }


def _call(connection: psycopg.Connection, function: str, **arguments: Any) -> Any:
    named = sql.SQL(", ").join(
        sql.SQL("{} => {}").format(sql.Identifier(f"p_{name}"), sql.Placeholder(name))
        for name in arguments
    )
    query = sql.SQL("select factory.{}({})").format(sql.Identifier(function), named)
    return connection.execute(query, arguments).fetchone()[0]
