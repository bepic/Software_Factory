-- What an agent said about work that passed, for the owner to read.

-- Kept out of reason and evidence, because job_context gives those to later agents.
alter table factory.verdict add column explanation text;

drop function factory.record_result;

-- As before, but it also stores the explanation.
create function factory.record_result(
    p_job_id bigint, p_run_id bigint, p_result text, p_reason text, p_evidence jsonb,
    p_explanation text, p_commit_sha text,
    p_next_stage factory.stage, p_next_fix_round integer,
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
    insert into verdict (job_id, run_id, result, reason, evidence, explanation)
        values (p_job_id, p_run_id, p_result, p_reason, p_evidence, p_explanation)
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

grant execute on function factory.record_result to factory_runner;
