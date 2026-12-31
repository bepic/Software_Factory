-- Stories that the owner approves together, and that are built one after another.

create table factory.row_place (
    story_id bigint primary key references factory.entity,
    row_number bigint not null,
    position integer not null check (position > 0),
    unique (row_number, position)
);

-- Stories that can't start yet, because one before them in their row isn't over or
-- doesn't match git. A story that has already begun is never held back.
create view factory.held_back_story as
select place.story_id from factory.row_place place
where exists (
    select from factory.row_place earlier
    join factory.story_state state on state.story_id = earlier.story_id
    where earlier.row_number = place.row_number and earlier.position < place.position
        and (not state.finished or exists (
            select from factory.drift_flag flag
            where flag.story_id = earlier.story_id and flag.resolved_at is null))
) and not exists (
    select from factory.job join factory.job_event event on event.job_id = job.id
    where job.story_id = place.story_id and event.to_state = 'claimed'
);

-- Approves all of these proposals or none, and returns their names.
create function factory.approve_row(p_items text[], p_person_id bigint) returns text[]
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_item text;
    v_proposal proposal;
    v_version_id bigint;
    v_row_number bigint;
    v_names text[] := '{}';
begin
    -- Two rows approved at the same moment would both find no open row.
    lock table row_place in exclusive mode;
    if cardinality(p_items) < 2 then
        raise exception 'a row needs at least two stories';
    end if;
    select item into v_item from unnest(p_items) item
        group by item having count(*) > 1 limit 1;
    if found then
        raise exception '% is named twice', v_item;
    end if;
    if exists (select from row_place join story_state using (story_id)
               where not finished) then
        raise exception 'another row is open until all its stories finish or end';
    end if;
    select coalesce(max(row_number), 0) + 1 into v_row_number from row_place;
    foreach v_item in array p_items loop
        select * into v_proposal from proposal
            where 'p' || id = v_item and kind = 'story' and state = 'pending'
                and replaces_version_id is null;
        if not found then
            raise exception '% is not a new story that waits for approval', v_item;
        end if;
        v_version_id := approve_proposal(v_proposal.id, p_person_id);
        v_names := v_names || v_proposal.name;
        insert into row_place (story_id, row_number, position)
            select entity_id, v_row_number, cardinality(v_names)
            from entity_version where id = v_version_id;
    end loop;
    return v_names;
end $$;

-- As before, but a story in a row waits for its turn. The caller can also ask for one
-- job, because an owner's answer can free an older one at any time.
drop function factory.claim_job;

create function factory.claim_job(p_claimed_by text, p_job_id bigint) returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_job_id bigint;
begin
    select id into v_job_id from job where state = 'queued'
        and (p_job_id is null or id = p_job_id)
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

grant select on factory.row_place, factory.held_back_story
    to factory_owner, factory_runner;
grant execute on function factory.approve_row to factory_owner;
grant execute on function factory.claim_job to factory_runner;
