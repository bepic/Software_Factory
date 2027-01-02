"""Reads everything the status page shows."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from factory.config import FACTORY_PROJECT
from factory.ledger import (
    IS_ABOUT_REPO,
    NEXT_TRY_AT,
    RUN_WAS_INTERRUPTED,
    count_interruptions,
    count_restarts,
    find_wait,
    is_runner_on,
    list_factory_changes,
    read_rows,
)

CHANGES_SHOWN = 40

Rows = list[dict[str, Any]]


@dataclass(frozen=True)
class Status:
    viewed_at: datetime | None
    runner_is_on: bool
    # The Claude limit that the factory waits for.
    wait: dict[str, Any] | None
    # Every report of how full the Claude allowance is, the newest last.
    allowance_reports: Rows
    approved_work: Rows
    proposals: Rows
    examples_to_confirm: Rows
    # The newest card that asks for a final yes, also after its answer.
    final_question: dict[str, Any] | None
    stopped_jobs: Rows
    running: Rows
    queued: Rows
    drift: Rows
    done: Rows
    # Changes to the factory itself, the newest first.
    factory_changes: Rows
    changes: Rows
    examples: Rows
    story_costs: Rows
    workstream_costs: Rows
    stage_costs: Rows


def read_status(connection: psycopg.Connection) -> Status:
    # One snapshot, so the page never mixes two moments.
    with connection.transaction():
        connection.execute("set transaction isolation level repeatable read")
        marks = read_rows(connection, "select viewed_at from factory.view_mark")
        viewed_at = marks[0]["viewed_at"] if marks else None
        questions = read_rows(connection, FINAL_QUESTION)
        stopped_jobs = read_rows(connection, STOPPED_JOBS)
        running = read_rows(connection, RUNNING)
        queued = read_rows(connection, QUEUED)
        drift = read_rows(connection, DRIFT)
        done = read_rows(connection, DONE)
        approved_work = read_rows(connection, APPROVED_WORK)
        stories = stopped_jobs + running + queued + drift + done
        _add_attempts(connection, stories)
        _add_places(connection, stories)
        # A mismatch brings its own project, because it may belong to no story.
        _add_projects(approved_work, stopped_jobs + running + queued + done)
        return Status(
            viewed_at=viewed_at,
            runner_is_on=is_runner_on(connection),
            wait=find_wait(connection),
            allowance_reports=read_rows(connection, ALLOWANCE_REPORTS),
            approved_work=approved_work,
            proposals=read_rows(connection, PROPOSALS),
            examples_to_confirm=read_rows(connection, EXAMPLES_TO_CONFIRM),
            final_question=questions[0] if questions else None,
            stopped_jobs=stopped_jobs,
            running=running,
            queued=queued,
            drift=drift,
            done=done,
            factory_changes=list_factory_changes(connection),
            # One more than is shown, which tells whether any are left out.
            changes=read_rows(connection, CHANGES, [viewed_at, CHANGES_SHOWN + 1]),
            examples=read_rows(connection, EXAMPLES),
            story_costs=read_rows(connection, _group_costs(STORY_NAME)),
            workstream_costs=read_rows(
                connection, _group_costs("coalesce(cost.workstream, 'None')")
            ),
            stage_costs=read_rows(
                connection, _group_costs("replace(cost.stage, '_', ' ')")
            ),
        )


def _add_attempts(connection: psycopg.Connection, stories: Rows) -> None:
    """Give each story the finished attempts at its steps, oldest first."""
    story_ids = [story["story_id"] for story in stories]
    attempts = read_rows(connection, ATTEMPTS, [story_ids])
    for story in stories:
        story["attempts"] = [
            attempt for attempt in attempts if attempt["story_id"] == story["story_id"]
        ]


def _add_places(connection: psycopg.Connection, stories: Rows) -> None:
    """Give each story its place in its row, or None if it has none to show."""
    places = {place["story_id"]: place for place in read_rows(connection, PLACES)}
    for story in stories:
        story["place"] = places.get(story["story_id"])


def _add_projects(approved_work: Rows, stories: Rows) -> None:
    """Give each story the project to name, or None if there is only one."""
    projects = {entry["id"]: entry["project_to_name"] for entry in approved_work}
    for story in stories:
        story["project_to_name"] = projects[story["story_id"]]


ALLOWANCE_REPORTS = "select * from factory.allowance order by id"

# Both amounts stay empty when no run has recorded any.
SUM_COSTS = """select sum(charged_cost_usd) as charged_usd,
        sum(estimated_cost_usd) filter (where billing = 'subscription')
            as subscription_usd,
        count(*) filter (where outcome is not null and case billing
            when 'subscription' then estimated_cost_usd else charged_cost_usd
            end is null) as runs_without_cost,
        -- All runs of one job have the same.
        min(billing) as billing
    from factory.run"""

WAITED_FOR_CLAUDE = """exists (
    select from factory.limit_wait where limit_wait.run_id = run.id)"""

# With only one project, its name would tell the owner nothing.
PROJECT_TO_NAME = """case when (
        select count(*) from factory.entity where kind = 'project'
    ) > 1 then project.name end as project_to_name"""

# Goals, efforts and stories with their newest text and parent. An entity is created
# when it is first approved, so the order of the ids is the order of approval.
# A queued story is blocked while it has a flag, as in DRIFT.
APPROVED_WORK = f"""
select entity.id, entity.kind, entity.name, version.body, project.name as project,
    {PROJECT_TO_NAME},
    parent.to_entity_id as parent_id, story.stage, story.finished, story.merged,
    entity.id in (select story_id from factory.awaiting_final_yes) as awaits_final_yes,
    case when story.state = 'queued' and exists (
        select from factory.drift_flag flag
        where flag.story_id = entity.id and flag.resolved_at is null
    ) then 'blocked' else story.state end as state,
    cost.subscription_usd, cost.charged_usd, cost.runs_without_cost
from factory.entity
join factory.entity project on project.id = entity.project_id
join lateral (select id, body from factory.entity_version
              where entity_id = entity.id
              order by number desc limit 1) version on true
left join factory.link parent
    on parent.from_version_id = version.id and parent.kind = 'part_of'
left join factory.story_state story on story.story_id = entity.id
cross join lateral ({SUM_COSTS} where run.subject_id = entity.id) cost
where entity.kind in ('goal', 'epic', 'story') order by entity.id
"""

PROPOSALS = f"""
select proposal.id, proposal.kind, proposal.name, proposal.body, proposal.reason,
    proposal.proposed_at, author.name as author, replaced.body as replaced_body,
    {PROJECT_TO_NAME}
from factory.proposal
join factory.entity project on project.id = proposal.project_id
join factory.entity author on author.id = proposal.proposed_by_id
left join factory.entity_version replaced on replaced.id = proposal.replaces_version_id
where proposal.state = 'pending' order by proposal.id
"""

# The page never shows an example or its test, because agents can read files.
EXAMPLES_TO_CONFIRM = """
select example.id, epic.name as epic
from factory.example_outcome example
join factory.entity epic on epic.id = example.epic_id
where example.test is not null and example.confirmed_by_id is null
order by example.id
"""

# The other stories are those of Factory outside the row that were merged since its
# approval.
FINAL_QUESTION = f"""
select question.*, question.version = newest_merge.version as is_newest_merge, (
    select jsonb_agg(jsonb_build_object('id', state.story_id, 'name', state.name,
        'merged', state.merged, 'worked_when', (
            select body -> 'worked_when' from factory.entity_version
            where entity_id = state.story_id order by number desc limit 1
        )) order by place.position)
    from factory.row_place place join factory.story_state state using (story_id)
    where place.row_number = question.row_number) as stories, array(
    select story.name from factory.verdict
    join factory.job on job.id = verdict.job_id
    join factory.entity story on story.id = job.story_id
    join factory.entity project on project.id = story.project_id
    where project.name = '{FACTORY_PROJECT}'
    and verdict.evidence ? 'main_version' and verdict.recorded_at > (
        select min(approved_at) from factory.entity_version
        join factory.row_place place on place.story_id = entity_id
        where place.row_number = question.row_number
    ) and not exists (
        select from factory.row_place place
        where place.story_id = story.id and place.row_number = question.row_number
    ) order by verdict.id) as other_stories, (
    select note from factory.not_yet where question_id = question.id
    order by id desc limit 1) as not_yet_note
from factory.final_question question cross join factory.newest_merge
order by question.id desc limit 1
"""

EXAMPLES = """
select epic.name as epic, count(*) as total,
    count(*) filter (where passed) as passed,
    count(*) filter (where not passed) as failed
from factory.example_outcome example
join factory.entity epic on epic.id = example.epic_id
group by epic.id order by epic.id
"""

# A finished story no longer shows its place, but it still counts.
PLACES = """
select * from (
    select story_id, position, count(*) over (partition by row_number) as total
    from factory.row_place
) place
where story_id in (select story_id from factory.story_state where not finished)
"""

STOPPED_JOBS = """
select state.story_id, state.job_id, state.name, state.stage, state.state,
    state.fix_round, verdict.reason, verdict.evidence, verdict.recorded_at,
    job.stage_if_declined, state.merged
from factory.story_state state
join factory.job on job.id = state.job_id
join lateral (select * from factory.verdict where job_id = state.job_id
              order by id desc limit 1) verdict on true
where state.state in ('blocked', 'waiting_on_owner') order by verdict.recorded_at
"""

RUNNING = f"""
select state.story_id, state.name, state.stage, state.state, state.fix_round,
    state.claimed_at, agent.name as agent,
    {count_interruptions("state.job_id")} as interruptions
from factory.story_state state
left join factory.run on run.job_id = state.job_id and run.outcome is null
left join factory.entity agent on agent.id = run.agent_id
where state.state = 'claimed' order by state.claimed_at
"""

QUEUED = """
select story_id, name, stage, state.state, fix_round,
    story_id not in (select story_id from factory.held_back_story) as can_start
from factory.story_state state
where state.state = 'queued' and not exists (
    select from factory.drift_flag flag
    where flag.story_id = state.story_id and flag.resolved_at is null
) order by job_id
"""

# A queued job is held back while its story has a flag, so it shows as blocked.
DRIFT = f"""
select story.story_id, story.name, story.stage, story.fix_round,
    case story.state when 'queued' then 'blocked' else story.state end as state,
    flag.detail, flag.found_at, {IS_ABOUT_REPO} as is_about_repo,
    {NEXT_TRY_AT} as next_try_at, {PROJECT_TO_NAME}
from factory.drift_flag flag
join factory.entity project on project.id = flag.project_id
left join factory.story_state story on story.story_id = flag.story_id
where flag.resolved_at is null order by flag.id
"""

# The extra cost is that of the runs that were stopped or unusable, or in a fix round.
DONE = f"""
select state.story_id, state.name, state.stage, state.state, state.fix_round,
    state.merged, event.happened_at,
    (select min(job_event.happened_at) from factory.job_event
     join factory.job on job.id = job_event.job_id
     where job.story_id = state.story_id and to_state = 'claimed') as began_at,
    (select evidence ->> 'pull_request' from factory.verdict
     join factory.job on job.id = verdict.job_id
     where job.story_id = state.story_id and evidence ? 'pull_request'
     order by verdict.id desc limit 1) as pull_request,
    extra.subscription_usd as extra_subscription_usd,
    extra.charged_usd as extra_charged_usd,
    extra.runs_without_cost as extra_runs_without_cost
from factory.story_state state
join lateral (select happened_at from factory.job_event
              where job_id = state.job_id order by id desc limit 1) event on true
cross join lateral ({SUM_COSTS}
    where run.subject_id = state.story_id and not {WAITED_FOR_CLAUDE}
        and (run.outcome in ('failed', 'killed') or exists (
            select from factory.job where job.id = run.job_id and job.fix_round > 0
        ))) extra
where state.finished order by event.happened_at desc
"""

# An attempt is a job the runner recorded a result for. The owner's answer is a
# second verdict on the same job. An interrupted job is claimed again, so only its
# first claim tells when the attempt started. Handing the owner's change to the lead is
# no attempt at the review, because no reviewer ran.
ATTEMPTS = f"""
select job.story_id, job.stage, job.fix_round, verdict.result, verdict.reason,
    coalesce(verdict.evidence -> 'problems', '[]') as problems,
    coalesce(verdict.evidence -> 'notes', '[]') as notes,
    verdict.evidence ? 'asked_about_size' as asked_about_size,
    verdict.evidence ->> 'in_short' as in_short,
    exists (select from factory.row_place place where place.story_id = job.story_id
        and place.needs_final_yes) as needs_final_yes,
    exists (select from factory.row_place place where place.story_id = job.story_id
        and not place.stops_at_demo) as is_tried_with_row,
    verdict.explanation, agent.name as agent,
    verdict.recorded_at - (
        select min(happened_at) from factory.job_event
        where job_id = job.id and to_state = 'claimed'
    ) as duration,
    answer.result as answer, answer.reason as answer_reason,
    cost.subscription_usd, cost.charged_usd, cost.runs_without_cost, cost.billing,
    {count_interruptions("job.id")} as interruptions,
    {count_restarts("job.id")} as restarts,
    work.worker, work.limit_reached, work.unusable_runs
from factory.job
join factory.verdict on verdict.job_id = job.id and verdict.given_by_id is null
left join factory.run on run.id = verdict.run_id
left join factory.entity agent on agent.id = run.agent_id
left join factory.verdict answer
    on answer.job_id = job.id and answer.given_by_id is not null
cross join lateral ({SUM_COSTS} where run.job_id = job.id) cost
-- The verdict names no run if the step stopped before its agent started again.
cross join lateral (
    select min(worker.name) as worker,
        min(run.failure_reason) filter (where run.outcome = 'killed'
            and run.failure_reason <> '{RUN_WAS_INTERRUPTED}') as limit_reached,
        count(*) filter (where run.outcome = 'failed'
            and not {WAITED_FOR_CLAUDE}) as unusable_runs
    from factory.run join factory.entity worker on worker.id = run.agent_id
    where run.job_id = job.id
) work
where job.story_id = any(%s::bigint[])
    and not verdict.evidence ? 'change_handed_over'
order by job.id
"""

CHANGES = """
select * from (
    select proposed_at as at, proposal.kind || ' "' || proposal.name || '"' as subject,
        'proposed by ' || author.name as what
    from factory.proposal join factory.entity author on author.id = proposed_by_id
    union all
    select decided_at, kind || ' "' || proposal.name || '"',
        proposal.state || coalesce(': ' || decision_reason, '')
    from factory.proposal where decided_at is not null
    union all
    select recorded_at, 'story "' || story.name || '"',
        replace(job.stage, '_', ' ') || ' ' || replace(verdict.result, '_', ' ')
            || ': ' || verdict.reason
    from factory.verdict join factory.job on job.id = verdict.job_id
    join factory.entity story on story.id = job.story_id
    union all
    select found_at, coalesce('story "' || story.name || '"', 'git'), detail
    from factory.drift_flag flag
    left join factory.entity story on story.id = flag.story_id
) change
where change.at > coalesce(%s, '-infinity'::timestamptz)
order by change.at desc limit %s
"""

STORY_NAME = """(select story.name from factory.entity story
    where story.id = cost.subject_id and story.kind = 'story')"""


def _group_costs(name: str) -> str:
    # The name is one of the fixed expressions above, never someone's input.
    return f"""
    select name, sum(tokens) as tokens,
        sum(cost_usd) filter (where billing = 'subscription') as subscription_usd,
        sum(cost_usd) filter (where billing = 'token_billed') as charged_usd,
        sum(cost_usd) filter (where spent_on = 'merged') as merged,
        sum(cost_usd) filter (where spent_on = 'in progress') as in_progress,
        sum(cost_usd) filter (where spent_on = 'planning') as planning,
        sum(cost_usd) filter (where spent_on = 'fix rounds') as fix_rounds,
        sum(cost_usd) filter (where spent_on = 'lost') as lost,
        sum(cost_usd) filter (where spent_on = 'abandoned') as abandoned
    from (select {name} as name, cost.* from factory.run_cost cost) named
    where name is not null group by name order by sum(cost_usd) desc, name
    """
