-- A start of the factory is for one project, and leaves the work of others alone.

-- Every flag so far is about the repo of Factory. Nobody kept when it was last found.
alter table factory.drift_flag
    add column project_id bigint references factory.entity,
    add column last_found_at timestamptz;
update factory.drift_flag set project_id = project.id, last_found_at = found_at
    from factory.entity project
    where project.kind = 'project' and project.name = 'Factory';
alter table factory.drift_flag
    alter column project_id set not null,
    alter column last_found_at set not null,
    alter column last_found_at set default now();

-- Two repos can each have a branch with the same name that belongs to no story.
drop index factory.one_open_flag;
create unique index one_open_flag on factory.drift_flag (project_id, story_id, detail)
    nulls not distinct where resolved_at is null;

-- Internal helper, granted to no login. Without a name, it is the only project.
create function factory.find_project(p_name text) returns bigint
language plpgsql stable set search_path = factory, pg_temp as $$
declare
    v_project_id bigint;
begin
    if p_name is null then
        v_project_id := only_project();
        if v_project_id is null then
            raise exception 'The ledger has several projects. Say which one is meant.';
        end if;
        return v_project_id;
    end if;
    select id into v_project_id from entity where kind = 'project' and name = p_name;
    if not found then
        raise exception 'The ledger has no project named "%".', p_name;
    end if;
    return v_project_id;
end $$;

-- The old versions go, because a call without a project would fit both.
drop function factory.claim_job;
drop function factory.requeue_interrupted_jobs;
drop function factory.record_drift;

-- As before, but only for jobs of one project.
create function factory.claim_job(
    p_claimed_by text, p_job_id bigint, p_project text default null
) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_project);
    v_job_id bigint;
begin
    select id into v_job_id from job where state = 'queued'
        and (p_job_id is null or id = p_job_id)
        and project_of(story_id) = v_project_id
        and not exists (select from drift_flag
                        where drift_flag.story_id = job.story_id
                            and resolved_at is null)
        and story_id not in (select story_id from held_back_story)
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

-- As before, but only for jobs of one project. Only its own start can see the files
-- that an interrupted job left behind.
create function factory.requeue_interrupted_jobs(
    p_claimed_by text, p_project text default null
) returns bigint[]
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_project);
    v_job_ids bigint[];
begin
    select coalesce(array_agg(id order by id), '{}') into v_job_ids
        from job where state = 'claimed' and claimed_by = p_claimed_by
            and project_of(story_id) = v_project_id;
    update run set outcome = 'killed', finished_at = now(),
        failure_reason = 'The runner stopped during this run'
        where job_id = any(v_job_ids) and outcome is null;
    update job set state = 'queued', claimed_by = null, claimed_at = null
        where id = any(v_job_ids);
    insert into job_event (job_id, from_state, to_state)
        select unnest(v_job_ids), 'claimed', 'queued';
    return v_job_ids;
end $$;

-- Takes everything found now in the repo of one project. A flag of that project that
-- is no longer found is resolved, and one that is found again gets the new time.
create function factory.record_drift(p_found jsonb, p_project text default null)
returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_project);
begin
    update drift_flag set resolved_at = now()
        where resolved_at is null and project_id = v_project_id and not exists (
            select from jsonb_to_recordset(p_found)
                as found (story_id bigint, detail text)
            where found.story_id is not distinct from drift_flag.story_id
                and found.detail = drift_flag.detail
        );
    -- What is still open was found again.
    update drift_flag set last_found_at = now()
        where resolved_at is null and project_id = v_project_id;
    insert into drift_flag (project_id, story_id, detail)
        select v_project_id, found.story_id, found.detail
        from jsonb_to_recordset(p_found) as found (story_id bigint, detail text)
        on conflict do nothing;
end $$;

grant execute on function factory.claim_job, factory.requeue_interrupted_jobs,
    factory.record_drift to factory_runner;
