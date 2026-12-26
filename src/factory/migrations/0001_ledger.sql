-- Every write goes through a function in this file. No login may write to a
-- table directly, so the rules hold for any client: Python, a plugin, a cloud app.

create schema factory;

-- Postgres lets everyone execute new functions unless told otherwise.
alter default privileges revoke execute on functions from public;

create domain factory.stage as text check (value in (
    'planning', 'architecture_check', 'test_writing', 'building',
    'reviewing', 'demo', 'merging', 'architecture_record'
));

-- Entities -----------------------------------------------------------------

create table factory.entity (
    id bigint generated always as identity primary key,
    kind text not null check (kind in (
        'goal', 'decision', 'epic', 'story', 'rule',
        'workstream', 'project', 'person', 'agent'
    )),
    name text not null check (name <> ''),
    created_at timestamptz not null default now(),
    unique (kind, name)
);

create table factory.run (
    id bigint generated always as identity primary key,
    job_id bigint,
    subject_id bigint not null references factory.entity,
    agent_id bigint not null references factory.entity,
    stage factory.stage not null,
    tool text not null,
    model text not null,
    billing text not null check (billing in ('subscription', 'token_billed')),
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    outcome text check (outcome in ('succeeded', 'failed', 'killed')),
    input_tokens bigint check (input_tokens >= 0),
    output_tokens bigint check (output_tokens >= 0),
    cache_read_tokens bigint check (cache_read_tokens >= 0),
    cache_write_tokens bigint check (cache_write_tokens >= 0),
    estimated_cost_usd numeric(12, 6) check (estimated_cost_usd >= 0),
    charged_cost_usd numeric(12, 6) check (charged_cost_usd >= 0),
    usage_limit_hit text,
    check ((finished_at is null) = (outcome is null)),
    -- A subscription run has no charge of its own, only an estimate.
    check (billing = 'token_billed' or charged_cost_usd is null)
);

create table factory.proposal (
    id bigint generated always as identity primary key,
    kind text not null check (kind in ('goal', 'decision', 'epic', 'story', 'rule')),
    name text not null check (name <> ''),
    body jsonb not null check (jsonb_typeof(body) = 'object'),
    reason text not null check (reason <> ''),
    part_of_id bigint references factory.entity,
    replaces_version_id bigint,
    proposed_by_id bigint not null references factory.entity,
    run_id bigint references factory.run,
    proposed_at timestamptz not null default now(),
    state text not null default 'pending'
        check (state in ('pending', 'approved', 'rejected')),
    decided_by_id bigint references factory.entity,
    decided_at timestamptz,
    decision_reason text,
    check ((state = 'pending') = (decided_by_id is null)),
    check ((state = 'pending') = (decided_at is null)),
    constraint story_is_complete check (kind <> 'story' or coalesce(
        jsonb_typeof(body -> 'criteria') = 'array'
        and body -> 'criteria' <> '[]'::jsonb
        and jsonb_typeof(body -> 'demoable') = 'boolean'
        and jsonb_typeof(body -> 'before') = 'string'
        and jsonb_typeof(body -> 'after') = 'string', false))
);

create table factory.entity_version (
    id bigint generated always as identity primary key,
    entity_id bigint not null references factory.entity,
    number integer not null check (number > 0),
    body jsonb not null,
    proposal_id bigint not null unique references factory.proposal,
    made_by_id bigint not null references factory.entity,
    approved_by_id bigint not null references factory.entity,
    approved_at timestamptz not null default now(),
    replaces_version_id bigint unique references factory.entity_version,
    unique (entity_id, number),
    check ((number = 1) = (replaces_version_id is null))
);

alter table factory.proposal
    add foreign key (replaces_version_id) references factory.entity_version;

create table factory.proposal_source (
    proposal_id bigint not null references factory.proposal,
    version_id bigint not null references factory.entity_version,
    primary key (proposal_id, version_id)
);

-- Links start from a version, so an old version keeps the links it had.
create table factory.link (
    id bigint generated always as identity primary key,
    from_version_id bigint not null references factory.entity_version,
    kind text not null check (kind in ('built_on', 'part_of')),
    to_entity_id bigint not null references factory.entity,
    to_version_id bigint references factory.entity_version,
    check ((kind = 'built_on') = (to_version_id is not null)),
    unique nulls not distinct (from_version_id, kind, to_entity_id, to_version_id)
);

create table factory.note (
    id bigint generated always as identity primary key,
    entity_id bigint not null references factory.entity,
    run_id bigint not null references factory.run,
    body text not null check (body <> ''),
    written_at timestamptz not null default now()
);

create table factory.example_outcome (
    id bigint generated always as identity primary key,
    epic_id bigint not null references factory.entity,
    outcome text not null check (outcome <> ''),
    written_by_id bigint not null references factory.entity,
    written_at timestamptz not null default now()
);

-- Jobs ---------------------------------------------------------------------

create table factory.job (
    id bigint generated always as identity primary key,
    story_id bigint not null references factory.entity,
    stage factory.stage not null,
    fix_round integer not null default 0 check (fix_round >= 0),
    state text not null default 'queued' check (state in (
        'queued', 'claimed', 'passed', 'failed', 'blocked', 'waiting_on_owner'
    )),
    claimed_by text,
    claimed_at timestamptz,
    commit_sha text,
    created_at timestamptz not null default now(),
    check ((state = 'queued') = (claimed_by is null)),
    check ((claimed_by is null) = (claimed_at is null))
);

-- Two unfinished jobs for one story would let two sessions build it at once.
create unique index one_open_job_per_story on factory.job (story_id)
    where state in ('queued', 'claimed');

alter table factory.run add foreign key (job_id) references factory.job;

create table factory.verdict (
    id bigint generated always as identity primary key,
    job_id bigint not null references factory.job,
    run_id bigint references factory.run,
    result text not null
        check (result in ('passed', 'failed', 'blocked', 'waiting_on_owner')),
    reason text not null check (reason <> ''),
    evidence jsonb not null default '{}',
    recorded_at timestamptz not null default now()
);

create table factory.job_event (
    id bigint generated always as identity primary key,
    job_id bigint not null references factory.job,
    from_state text,
    to_state text not null,
    verdict_id bigint references factory.verdict,
    happened_at timestamptz not null default now()
);

-- History can't be rewritten, not even by the admin login by accident.
create function factory.refuse_history_change() returns trigger
language plpgsql as $$
begin
    raise exception '% is append-only', tg_table_name;
end $$;

create trigger append_only before update or delete on factory.entity_version
    for each row execute function factory.refuse_history_change();
create trigger append_only before update or delete on factory.link
    for each row execute function factory.refuse_history_change();
create trigger append_only before update or delete on factory.verdict
    for each row execute function factory.refuse_history_change();
create trigger append_only before update or delete on factory.job_event
    for each row execute function factory.refuse_history_change();

-- Internal helpers, granted to no login ------------------------------------

create function factory.require_kind(p_entity_id bigint, p_kind text) returns void
language plpgsql set search_path = factory, pg_temp as $$
begin
    if not exists (select from entity where id = p_entity_id and kind = p_kind) then
        raise exception 'entity % is not a known %', p_entity_id, p_kind;
    end if;
end $$;

create function factory.require_running(p_run_id bigint) returns bigint
language plpgsql set search_path = factory, pg_temp as $$
declare
    v_agent_id bigint;
begin
    select agent_id into v_agent_id from run
        where id = p_run_id and outcome is null;
    if not found then
        raise exception 'run % is not running', p_run_id;
    end if;
    return v_agent_id;
end $$;

create function factory.queue_job(
    p_story_id bigint, p_stage factory.stage, p_fix_round integer
) returns bigint
language plpgsql set search_path = factory, pg_temp as $$
declare
    v_job_id bigint;
begin
    insert into job (story_id, stage, fix_round)
        values (p_story_id, p_stage, p_fix_round) returning id into v_job_id;
    insert into job_event (job_id, to_state) values (v_job_id, 'queued');
    return v_job_id;
end $$;

create function factory.store_proposal(
    p_proposed_by_id bigint, p_run_id bigint, p_kind text, p_name text,
    p_body jsonb, p_reason text, p_source_version_ids bigint[], p_part_of_id bigint
) returns bigint
language plpgsql set search_path = factory, pg_temp as $$
declare
    v_proposal_id bigint;
    v_current_version_id bigint;
begin
    select version.id into v_current_version_id
        from entity_version version join entity on entity.id = version.entity_id
        where entity.kind = p_kind and entity.name = p_name
        order by version.number desc limit 1;
    insert into proposal (kind, name, body, reason, part_of_id,
                          replaces_version_id, proposed_by_id, run_id)
        values (p_kind, p_name, p_body, p_reason, p_part_of_id,
                v_current_version_id, p_proposed_by_id, p_run_id)
        returning id into v_proposal_id;
    insert into proposal_source (proposal_id, version_id)
        select distinct v_proposal_id, unnest(p_source_version_ids);
    return v_proposal_id;
end $$;

create function factory.lock_pending_proposal(p_proposal_id bigint)
returns factory.proposal
language plpgsql set search_path = factory, pg_temp as $$
declare
    v_proposal proposal;
begin
    select * into v_proposal from proposal where id = p_proposal_id for update;
    if not found then
        raise exception 'proposal % does not exist', p_proposal_id;
    end if;
    if v_proposal.state <> 'pending' then
        raise exception 'proposal % is already %', p_proposal_id, v_proposal.state;
    end if;
    return v_proposal;
end $$;

create function factory.copy_proposal_links(
    p_proposal factory.proposal, p_version_id bigint
) returns void
language plpgsql set search_path = factory, pg_temp as $$
begin
    insert into link (from_version_id, kind, to_entity_id, to_version_id)
        select p_version_id, 'built_on', source.entity_id, source.id
        from proposal_source
        join entity_version source on source.id = proposal_source.version_id
        where proposal_source.proposal_id = p_proposal.id;
    -- A change that names no parent stays under the parent it had.
    insert into link (from_version_id, kind, to_entity_id)
        select p_version_id, 'part_of', parent_id from (
            select p_proposal.part_of_id as parent_id
            where p_proposal.part_of_id is not null
            union all
            select to_entity_id from link
            where p_proposal.part_of_id is null and kind = 'part_of'
                and from_version_id = p_proposal.replaces_version_id
        ) parent;
end $$;

-- Owner operations ---------------------------------------------------------

create function factory.register_entity(p_kind text, p_name text) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_entity_id bigint;
begin
    if p_kind not in ('workstream', 'project', 'person', 'agent') then
        raise exception 'a % must be proposed and approved', p_kind;
    end if;
    insert into entity (kind, name) values (p_kind, p_name)
        returning id into v_entity_id;
    return v_entity_id;
end $$;

create function factory.propose_as_person(
    p_person_id bigint, p_kind text, p_name text, p_body jsonb, p_reason text,
    p_source_version_ids bigint[], p_part_of_id bigint
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_kind(p_person_id, 'person');
    return store_proposal(p_person_id, null, p_kind, p_name, p_body, p_reason,
                          p_source_version_ids, p_part_of_id);
end $$;

create function factory.approve_proposal(p_proposal_id bigint, p_person_id bigint)
returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_proposal proposal;
    v_replaced entity_version;
    v_entity_id bigint;
    v_version_id bigint;
begin
    perform require_kind(p_person_id, 'person');
    v_proposal := lock_pending_proposal(p_proposal_id);
    if v_proposal.replaces_version_id is null then
        if exists (select from entity
                   where kind = v_proposal.kind and name = v_proposal.name) then
            raise exception '% "%" was approved after this proposal was made',
                v_proposal.kind, v_proposal.name;
        end if;
        insert into entity (kind, name) values (v_proposal.kind, v_proposal.name)
            returning id into v_entity_id;
    else
        select * into v_replaced from entity_version
            where id = v_proposal.replaces_version_id;
        v_entity_id := v_replaced.entity_id;
        if exists (select from entity_version
                   where replaces_version_id = v_replaced.id) then
            raise exception '% "%" changed after this proposal was made',
                v_proposal.kind, v_proposal.name;
        end if;
    end if;
    insert into entity_version (entity_id, number, body, proposal_id, made_by_id,
                                approved_by_id, replaces_version_id)
        values (v_entity_id, coalesce(v_replaced.number, 0) + 1, v_proposal.body,
                v_proposal.id, v_proposal.proposed_by_id, p_person_id,
                v_proposal.replaces_version_id)
        returning id into v_version_id;
    perform copy_proposal_links(v_proposal, v_version_id);
    update proposal set state = 'approved', decided_by_id = p_person_id,
        decided_at = now() where id = v_proposal.id;
    if v_proposal.kind = 'story' and v_replaced.id is null then
        perform queue_job(v_entity_id, 'architecture_check', 0);
    end if;
    return v_version_id;
end $$;

create function factory.reject_proposal(
    p_proposal_id bigint, p_person_id bigint, p_reason text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_kind(p_person_id, 'person');
    perform lock_pending_proposal(p_proposal_id);
    update proposal set state = 'rejected', decided_by_id = p_person_id,
        decided_at = now(), decision_reason = p_reason where id = p_proposal_id;
end $$;

create function factory.add_example_outcome(
    p_epic_id bigint, p_person_id bigint, p_outcome text
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_outcome_id bigint;
begin
    perform require_kind(p_epic_id, 'epic');
    perform require_kind(p_person_id, 'person');
    insert into example_outcome (epic_id, outcome, written_by_id)
        values (p_epic_id, p_outcome, p_person_id) returning id into v_outcome_id;
    return v_outcome_id;
end $$;

-- Agent operations ---------------------------------------------------------

-- The author is the run's agent, so an agent can't sign as someone else.
create function factory.propose(
    p_run_id bigint, p_kind text, p_name text, p_body jsonb, p_reason text,
    p_source_version_ids bigint[], p_part_of_id bigint
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    return store_proposal(require_running(p_run_id), p_run_id, p_kind, p_name,
                          p_body, p_reason, p_source_version_ids, p_part_of_id);
end $$;

create function factory.write_note(p_run_id bigint, p_entity_id bigint, p_body text)
returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_note_id bigint;
begin
    perform require_running(p_run_id);
    insert into note (entity_id, run_id, body) values (p_entity_id, p_run_id, p_body)
        returning id into v_note_id;
    return v_note_id;
end $$;

-- Runner operations --------------------------------------------------------

create function factory.claim_job(p_claimed_by text) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job_id bigint;
begin
    select id into v_job_id from job where state = 'queued'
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

create function factory.start_run(
    p_agent_id bigint, p_subject_id bigint, p_stage factory.stage, p_job_id bigint,
    p_tool text, p_model text, p_billing text
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_run_id bigint;
begin
    perform require_kind(p_agent_id, 'agent');
    if p_job_id is not null and not exists (
        select from job where id = p_job_id and state = 'claimed'
            and story_id = p_subject_id and stage = p_stage
    ) then
        raise exception 'job % is not claimed for this story and stage', p_job_id;
    end if;
    insert into run (agent_id, subject_id, stage, job_id, tool, model, billing)
        values (p_agent_id, p_subject_id, p_stage, p_job_id, p_tool, p_model,
                p_billing)
        returning id into v_run_id;
    return v_run_id;
end $$;

create function factory.finish_run(
    p_run_id bigint, p_outcome text, p_input_tokens bigint, p_output_tokens bigint,
    p_cache_read_tokens bigint, p_cache_write_tokens bigint,
    p_estimated_cost_usd numeric, p_charged_cost_usd numeric, p_usage_limit_hit text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    update run set outcome = p_outcome, finished_at = now(),
        input_tokens = p_input_tokens, output_tokens = p_output_tokens,
        cache_read_tokens = p_cache_read_tokens,
        cache_write_tokens = p_cache_write_tokens,
        estimated_cost_usd = p_estimated_cost_usd,
        charged_cost_usd = p_charged_cost_usd, usage_limit_hit = p_usage_limit_hit
        where id = p_run_id and outcome is null;
    if not found then
        raise exception 'run % is not running', p_run_id;
    end if;
end $$;

-- Returns the id of the next job, or null when the story stops here.
create function factory.record_result(
    p_job_id bigint, p_run_id bigint, p_result text, p_reason text, p_evidence jsonb,
    p_commit_sha text, p_next_stage factory.stage, p_next_fix_round integer
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_story_id bigint;
    v_verdict_id bigint;
begin
    select story_id into v_story_id from job
        where id = p_job_id and state = 'claimed' for update;
    if not found then
        raise exception 'job % is not claimed', p_job_id;
    end if;
    if p_run_id is not null and not exists (
        select from run where id = p_run_id and job_id = p_job_id
    ) then
        raise exception 'run % does not belong to job %', p_run_id, p_job_id;
    end if;
    if p_next_stage is not null and p_result not in ('passed', 'failed') then
        raise exception 'a % job has no next stage', p_result;
    end if;
    insert into verdict (job_id, run_id, result, reason, evidence)
        values (p_job_id, p_run_id, p_result, p_reason, p_evidence)
        returning id into v_verdict_id;
    update job set state = p_result, commit_sha = p_commit_sha where id = p_job_id;
    insert into job_event (job_id, from_state, to_state, verdict_id)
        values (p_job_id, 'claimed', p_result, v_verdict_id);
    if p_next_stage is null then
        return null;
    end if;
    return queue_job(v_story_id, p_next_stage, p_next_fix_round);
end $$;

-- Context ------------------------------------------------------------------

create function factory.job_context(p_job_id bigint) returns jsonb
language sql stable set search_path = factory, pg_temp as $$
    select jsonb_build_object(
        'job_id', job.id,
        'stage', job.stage,
        'fix_round', job.fix_round,
        'story_id', story.id,
        'story_name', story.name,
        'story', (select body from entity_version
                  where entity_id = story.id order by number desc limit 1),
        'verdicts', (select coalesce(jsonb_agg(jsonb_build_object(
                'stage', earlier.stage, 'fix_round', earlier.fix_round,
                'result', verdict.result, 'reason', verdict.reason,
                'evidence', verdict.evidence) order by verdict.id), '[]')
            from verdict join job earlier on earlier.id = verdict.job_id
            where earlier.story_id = story.id),
        'notes', (select coalesce(jsonb_agg(jsonb_build_object(
                'agent', author.name, 'body', note.body) order by note.id), '[]')
            from note join run on run.id = note.run_id
            join entity author on author.id = run.agent_id
            where note.entity_id = story.id)
    )
    from job join entity story on story.id = job.story_id
    where job.id = p_job_id
$$;

-- Permissions --------------------------------------------------------------

do $$
declare
    v_role text;
begin
    -- Roles belong to the server, not the database, so they may already exist.
    foreach v_role in array array['factory_owner', 'factory_runner', 'factory_agent']
    loop
        if not exists (select from pg_roles where rolname = v_role) then
            execute format('create role %I nologin', v_role);
        end if;
    end loop;
end $$;

grant usage on schema factory to factory_owner, factory_runner, factory_agent;

grant select on all tables in schema factory to factory_owner, factory_runner;
-- Agents see neither the example outcomes nor proposals awaiting a decision.
grant select on factory.entity, factory.entity_version, factory.link, factory.note,
    factory.run, factory.job, factory.job_event, factory.verdict to factory_agent;

grant execute on function factory.job_context
    to factory_owner, factory_runner, factory_agent;
grant execute on function factory.register_entity, factory.propose_as_person,
    factory.approve_proposal, factory.reject_proposal, factory.add_example_outcome
    to factory_owner;
grant execute on function factory.claim_job, factory.start_run, factory.finish_run,
    factory.record_result to factory_runner;
grant execute on function factory.propose, factory.write_note to factory_agent;
