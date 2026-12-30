-- Each Claude limit that stopped a step, and until when the factory waits for it.

create table factory.limit_wait (
    id bigint generated always as identity primary key,
    run_id bigint not null unique references factory.run,
    -- Claude's own word for it, if it gave one.
    kind text,
    hit_at timestamptz not null default now(),
    -- Empty when Claude gave no time that can be right.
    resets_at timestamptz,
    next_try_at timestamptz not null
);

-- Closes the run and puts its job back in the queue in one go, so a wait without a
-- queued step can't exist. The reset time is in seconds since 1970, as Claude gives it.
create function factory.wait_for_limit(
    p_run_id bigint, p_failure_reason text, p_kind text, p_resets_at double precision
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job_id bigint;
    v_resets_at timestamptz;
begin
    perform require_running(p_run_id);
    select job.id into v_job_id from job join run on run.job_id = job.id
        where run.id = p_run_id and job.state = 'claimed' for update of job;
    if not found then
        raise exception 'run % belongs to no claimed job', p_run_id;
    end if;
    -- Compared as numbers, because a number that is far too large has no date.
    if p_resets_at > extract(epoch from now())
        and p_resets_at <= extract(epoch from now() + interval '8 days') then
        v_resets_at := to_timestamp(p_resets_at);
    end if;
    update run set outcome = 'failed', failure_reason = p_failure_reason,
        finished_at = now() where id = p_run_id;
    insert into limit_wait (run_id, kind, resets_at, next_try_at)
        values (p_run_id, p_kind, v_resets_at,
                coalesce(v_resets_at, now() + interval '30 minutes'));
    update job set state = 'queued', claimed_by = null, claimed_at = null
        where id = v_job_id;
    insert into job_event (job_id, from_state, to_state)
        values (v_job_id, 'claimed', 'queued');
end $$;

grant select on factory.limit_wait to factory_owner, factory_runner;
grant execute on function factory.wait_for_limit to factory_runner;
