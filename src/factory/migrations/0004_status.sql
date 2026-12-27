-- One command for every approval, what the status page shows, mismatches with
-- git, and the tests made from the owner's hidden examples.

-- Hidden examples ------------------------------------------------------------

insert into factory.entity (kind, name) values ('agent', 'examiner')
    on conflict do nothing;

alter table factory.example_outcome
    add column test text,
    add column test_run_id bigint references factory.run,
    add column confirmed_by_id bigint references factory.entity,
    add column refusal_reason text,
    add column checked_commit text,
    add column passed boolean,
    add column result text,
    add check (confirmed_by_id is null or test is not null),
    add check ((checked_commit is null) = (passed is null));

create function factory.store_example_test(
    p_outcome_id bigint, p_run_id bigint, p_test text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    update example_outcome set test = p_test, test_run_id = p_run_id,
        refusal_reason = null
        where id = p_outcome_id and confirmed_by_id is null;
    if not found then
        raise exception 'example % does not exist or its test is confirmed',
            p_outcome_id;
    end if;
end $$;

create function factory.record_example_result(
    p_outcome_id bigint, p_commit text, p_passed boolean, p_result text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    update example_outcome set checked_commit = p_commit, passed = p_passed,
        result = p_result
        where id = p_outcome_id and confirmed_by_id is not null;
    if not found then
        raise exception 'the test of example % is not confirmed', p_outcome_id;
    end if;
end $$;

create function factory.answer_example(
    p_outcome_id bigint, p_person_id bigint, p_approved boolean, p_reason text
) returns void
language plpgsql set search_path = factory, pg_temp as $$
begin
    update example_outcome set
        confirmed_by_id = case when p_approved then p_person_id end,
        test = case when p_approved then test end,
        refusal_reason = case when p_approved then null else p_reason end
        where id = p_outcome_id and test is not null and confirmed_by_id is null;
    if not found then
        raise exception 'example % has no test waiting for an answer', p_outcome_id;
    end if;
end $$;

-- One operation for every approval -------------------------------------------

-- An item is a letter and a number: p for a proposal, j for a job, e for an
-- example's test. Any client can offer approvals by calling only this.
create function factory.decide(
    p_item text, p_person_id bigint, p_approved boolean, p_reason text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_id bigint;
begin
    perform require_kind(p_person_id, 'person');
    if p_item !~ '^[pje][0-9]{1,18}$' then
        raise exception '"%" is not an item that can be decided', p_item;
    end if;
    if not p_approved and coalesce(p_reason, '') = '' then
        raise exception 'declining needs a reason';
    end if;
    v_id := substr(p_item, 2)::bigint;
    case left(p_item, 1)
        when 'p' then
            if p_approved then
                perform approve_proposal(v_id, p_person_id);
            else
                perform reject_proposal(v_id, p_person_id, p_reason);
            end if;
        when 'j' then
            perform answer_job(v_id, p_person_id, p_approved,
                               coalesce(nullif(p_reason, ''), 'Approved'));
        when 'e' then
            perform answer_example(v_id, p_person_id, p_approved, p_reason);
    end case;
end $$;

-- What changed since the owner last looked -----------------------------------

create table factory.view_mark (
    person_id bigint primary key references factory.entity,
    viewed_at timestamptz not null
);

create function factory.mark_viewed(p_person_id bigint) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_kind(p_person_id, 'person');
    insert into view_mark (person_id, viewed_at) values (p_person_id, now())
        on conflict (person_id) do update set viewed_at = now();
end $$;

-- Mismatches with git --------------------------------------------------------

create table factory.drift_flag (
    id bigint generated always as identity primary key,
    -- Empty when a branch belongs to no story.
    story_id bigint references factory.entity,
    detail text not null,
    found_at timestamptz not null default now(),
    resolved_at timestamptz
);
create unique index one_open_flag on factory.drift_flag (story_id, detail)
    nulls not distinct where resolved_at is null;

-- Takes everything found now. A flag that is no longer found is resolved.
create function factory.record_drift(p_found jsonb) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    update drift_flag set resolved_at = now()
        where resolved_at is null and not exists (
            select from jsonb_to_recordset(p_found)
                as found (story_id bigint, detail text)
            where found.story_id is not distinct from drift_flag.story_id
                and found.detail = drift_flag.detail
        );
    insert into drift_flag (story_id, detail)
        select found.story_id, found.detail
        from jsonb_to_recordset(p_found) as found (story_id bigint, detail text)
        on conflict do nothing;
end $$;

-- As before, but a story that doesn't match git waits until it does.
create or replace function factory.claim_job(p_claimed_by text) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job_id bigint;
begin
    select id into v_job_id from job where state = 'queued'
        and not exists (select from drift_flag
                        where drift_flag.story_id = job.story_id
                            and resolved_at is null)
        order by id limit 1 for update skip locked;
    if not found then
        return null;
    end if;
    update job set state = 'claimed', claimed_by = p_claimed_by, claimed_at = now()
        where id = v_job_id;
    insert into job_event (job_id, from_state, to_state)
        values (v_job_id, 'queued', 'claimed');
    return v_job_id;
end $$;

-- Costs ----------------------------------------------------------------------

-- Stages whose work was done. The owner's "try again" also passes a stopped job,
-- but that job did nothing, so only jobs the runner passed count.
create view factory.completed_stage as
select job.story_id, job.stage
from factory.job join factory.job_event event on event.job_id = job.id
where event.from_state = 'claimed' and event.to_state = 'passed';

-- Where each story is now, judged by its newest job.
create view factory.story_state as
select distinct on (job.story_id)
    job.story_id, story.name, job.id as job_id, job.stage, job.fix_round,
    job.state, job.claimed_at,
    exists (select from factory.completed_stage done
            where done.story_id = job.story_id and done.stage = 'merging') as merged,
    exists (select from factory.completed_stage done
            where done.story_id = job.story_id and done.stage = 'test_writing')
        as built,
    job.state in ('passed', 'failed') as finished
from factory.job join factory.entity story on story.id = job.story_id
order by job.story_id, job.id desc;

create view factory.run_cost as
with recursive above (entity_id, ancestor_id, depth) as (
    select id, id, 0 from factory.entity
    union
    select above.entity_id, link.to_entity_id, above.depth + 1
    from above
    join lateral (select id from factory.entity_version
                  where entity_id = above.ancestor_id
                  order by number desc limit 1) latest on true
    join factory.link on link.from_version_id = latest.id and link.kind = 'part_of'
    where above.depth < 10
)
select
    run.id as run_id, run.subject_id, run.stage, run.tool, run.model, run.billing,
    run.started_at,
    (select workstream.name from above
     join factory.entity workstream on workstream.id = above.ancestor_id
     where above.entity_id = run.subject_id and workstream.kind = 'workstream'
     order by above.depth limit 1) as workstream,
    coalesce(run.input_tokens, 0) + coalesce(run.output_tokens, 0)
        + coalesce(run.cache_read_tokens, 0) + coalesce(run.cache_write_tokens, 0)
        as tokens,
    coalesce(run.charged_cost_usd, run.estimated_cost_usd, 0) as cost_usd,
    case
        when run.outcome in ('failed', 'killed') then 'lost'
        when job.fix_round > 0 then 'fix rounds'
        when run.stage = 'planning' then 'planning'
        when story.merged then 'merged'
        when story.finished then 'abandoned'
        else 'in progress'
    end as spent_on
from factory.run
left join factory.job on job.id = run.job_id
left join factory.story_state story on story.story_id = run.subject_id;

-- Permissions ----------------------------------------------------------------

grant select on factory.view_mark, factory.drift_flag, factory.story_state,
    factory.completed_stage, factory.run_cost to factory_owner, factory_runner;
grant execute on function factory.decide, factory.mark_viewed to factory_owner;
grant execute on function factory.store_example_test, factory.record_example_result,
    factory.record_drift to factory_runner;
