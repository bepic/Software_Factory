-- What the runner needs beyond 0001: live usage, resuming after a kill, and
-- stopping for the owner with the next step already decided.

-- Usage ----------------------------------------------------------------------

alter table factory.run add column failure_reason text;

drop function factory.finish_run;

-- Called while the run is going, so a killed run still shows what it cost.
create function factory.record_usage(
    p_run_id bigint, p_input_tokens bigint, p_output_tokens bigint,
    p_cache_read_tokens bigint, p_cache_write_tokens bigint,
    p_estimated_cost_usd numeric, p_charged_cost_usd numeric, p_usage_limit_hit text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_running(p_run_id);
    update run set input_tokens = p_input_tokens, output_tokens = p_output_tokens,
        cache_read_tokens = p_cache_read_tokens,
        cache_write_tokens = p_cache_write_tokens,
        estimated_cost_usd = p_estimated_cost_usd,
        charged_cost_usd = p_charged_cost_usd, usage_limit_hit = p_usage_limit_hit
        where id = p_run_id;
end $$;

create function factory.finish_run(
    p_run_id bigint, p_outcome text, p_failure_reason text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_running(p_run_id);
    update run set outcome = p_outcome, failure_reason = p_failure_reason,
        finished_at = now() where id = p_run_id;
end $$;

-- Stopping for the owner -----------------------------------------------------

alter table factory.job
    add column stage_if_approved factory.stage,
    add column stage_if_declined factory.stage;

alter table factory.verdict add column given_by_id bigint references factory.entity;

drop function factory.record_result;

create function factory.record_result(
    p_job_id bigint, p_run_id bigint, p_result text, p_reason text, p_evidence jsonb,
    p_commit_sha text, p_next_stage factory.stage, p_next_fix_round integer,
    p_stage_if_approved factory.stage, p_stage_if_declined factory.stage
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
    if p_result in ('blocked', 'waiting_on_owner') then
        if p_next_stage is not null then
            raise exception 'a % job has no next stage', p_result;
        end if;
        -- Without this the owner's approval would lead nowhere.
        if p_stage_if_approved is null then
            raise exception 'a % job must say what approval leads to', p_result;
        end if;
    end if;
    insert into verdict (job_id, run_id, result, reason, evidence)
        values (p_job_id, p_run_id, p_result, p_reason, p_evidence)
        returning id into v_verdict_id;
    update job set state = p_result, commit_sha = p_commit_sha,
        stage_if_approved = p_stage_if_approved,
        stage_if_declined = p_stage_if_declined
        where id = p_job_id;
    insert into job_event (job_id, from_state, to_state, verdict_id)
        values (p_job_id, 'claimed', p_result, v_verdict_id);
    if p_next_stage is null then
        return null;
    end if;
    return queue_job(v_story_id, p_next_stage, p_next_fix_round);
end $$;

-- Returns the id of the next job, or null when the story ends here.
create function factory.answer_job(
    p_job_id bigint, p_person_id bigint, p_approved boolean, p_reason text
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job job;
    v_result text := case when p_approved then 'passed' else 'failed' end;
    v_next_stage factory.stage;
    v_verdict_id bigint;
begin
    perform require_kind(p_person_id, 'person');
    select * into v_job from job
        where id = p_job_id and state in ('blocked', 'waiting_on_owner') for update;
    if not found then
        raise exception 'job % is not waiting for an answer', p_job_id;
    end if;
    insert into verdict (job_id, given_by_id, result, reason)
        values (p_job_id, p_person_id, v_result, p_reason)
        returning id into v_verdict_id;
    update job set state = v_result where id = p_job_id;
    insert into job_event (job_id, from_state, to_state, verdict_id)
        values (p_job_id, v_job.state, v_result, v_verdict_id);
    v_next_stage := case when p_approved then v_job.stage_if_approved
                         else v_job.stage_if_declined end;
    if v_next_stage is null then
        return null;
    end if;
    -- A blocked job goes on where it was. An answer from the owner starts afresh.
    return queue_job(v_job.story_id, v_next_stage,
        case when v_job.state = 'blocked' then v_job.fix_round else 0 end);
end $$;

-- Resuming -------------------------------------------------------------------

-- Only safe when the caller knows no other runner uses this name.
create function factory.requeue_interrupted_jobs(p_claimed_by text)
returns bigint[]
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job_ids bigint[];
begin
    select coalesce(array_agg(id order by id), '{}') into v_job_ids
        from job where state = 'claimed' and claimed_by = p_claimed_by;
    update run set outcome = 'killed', finished_at = now(),
        failure_reason = 'The runner stopped during this run'
        where job_id = any(v_job_ids) and outcome is null;
    update job set state = 'queued', claimed_by = null, claimed_at = null
        where id = any(v_job_ids);
    insert into job_event (job_id, from_state, to_state)
        select unnest(v_job_ids), 'claimed', 'queued';
    return v_job_ids;
end $$;

-- Context --------------------------------------------------------------------

create or replace function factory.job_context(p_job_id bigint) returns jsonb
language sql stable set search_path = factory, pg_temp as $$
    with recursive ancestor (entity_id, depth) as (
        select story_id, 0 from job where id = p_job_id
        union
        select link.to_entity_id, ancestor.depth + 1
        from ancestor
        join lateral (select id from entity_version
                      where entity_id = ancestor.entity_id
                      order by number desc limit 1) latest on true
        join link on link.from_version_id = latest.id and link.kind = 'part_of'
        -- Nothing stops two entities naming each other as parent.
        where ancestor.depth < 10
    )
    select jsonb_build_object(
        'job_id', job.id,
        'stage', job.stage,
        'fix_round', job.fix_round,
        'story_id', story.id,
        'story_name', story.name,
        'story', (select body from entity_version
                  where entity_id = story.id order by number desc limit 1),
        'part_of', (select coalesce(jsonb_agg(jsonb_build_object(
                'kind', parent.kind, 'name', parent.name,
                'body', (select body from entity_version
                         where entity_id = parent.id order by number desc limit 1)
                ) order by ancestor.depth), '[]')
            from ancestor join entity parent on parent.id = ancestor.entity_id
            where ancestor.depth > 0),
        'commit_sha', (select commit_sha from job earlier
            where earlier.story_id = story.id and commit_sha is not null
            order by id desc limit 1),
        'verdicts', (select coalesce(jsonb_agg(jsonb_build_object(
                'stage', earlier.stage, 'fix_round', earlier.fix_round,
                'from_owner', verdict.given_by_id is not null,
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

-- Permissions ----------------------------------------------------------------

grant execute on function factory.answer_job to factory_owner;
grant execute on function factory.record_usage, factory.finish_run,
    factory.record_result, factory.requeue_interrupted_jobs to factory_runner;
