-- A row closes with the owner's final yes, which names the version it covers.

-- Rows from before this update keep closing with their last story.
alter table factory.row_place
    add column needs_final_yes boolean not null default false;
alter table factory.row_place alter column needs_final_yes set default true;

-- Each card that asked for a final yes. A later merge replaces it with a new one.
create table factory.final_question (
    id bigint generated always as identity primary key,
    row_number bigint not null,
    version text not null,
    asked_at timestamptz not null default now(),
    approved_by_id bigint references factory.entity,
    approved_at timestamptz,
    unique (row_number, version),
    check ((approved_by_id is null) = (approved_at is null))
);

-- Main right after the newest merge by the factory.
create view factory.newest_merge as
select evidence ->> 'main_version' as version from factory.verdict
where evidence ? 'main_version' order by id desc limit 1;

-- Merged stories whose row has no final yes yet.
create view factory.awaiting_final_yes as
select place.story_id, place.row_number
from factory.row_place place join factory.story_state state using (story_id)
where place.needs_final_yes and state.merged and not exists (
    select from factory.final_question question
    where question.row_number = place.row_number and approved_at is not null
);

create function factory.ask_for_final_yes() returns trigger
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    insert into final_question (row_number, version)
        select distinct waiting.row_number, newest_merge.version
        from awaiting_final_yes waiting cross join newest_merge
        where not exists (
            select from row_place place join story_state using (story_id)
            where place.row_number = waiting.row_number and not finished)
        on conflict do nothing;
    return null;
end $$;

-- Deferred, because a story looks finished until its next step is queued.
create constraint trigger ask_for_final_yes after insert on factory.job_event
    deferrable initially deferred
    for each row execute function factory.ask_for_final_yes();

-- The new rules stand in front of the two existing operations.
alter function factory.approve_row rename to approve_stories_of_row;
alter function factory.decide rename to decide_other_item;
revoke execute on function factory.approve_stories_of_row, factory.decide_other_item
    from factory_owner;

create function factory.approve_row(p_items text[], p_person_id bigint) returns text[]
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    lock table row_place in exclusive mode;
    if exists (select from row_place join story_state using (story_id)
               where needs_final_yes and (not finished or story_id in (
                   select story_id from awaiting_final_yes))) then
        raise exception 'another row is open until all its stories finish or end, and you give your final yes to those that were merged';
    end if;
    return approve_stories_of_row(p_items, p_person_id);
end $$;

-- As before, but r and a number is the card that asks for a final yes.
create function factory.decide(
    p_item text, p_person_id bigint, p_approved boolean, p_reason text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_question_id bigint;
    v_unfinished text;
begin
    if p_item !~ '^r[0-9]+$' then
        perform decide_other_item(p_item, p_person_id, p_approved, p_reason);
        return;
    end if;
    perform require_kind(p_person_id, 'person');
    select id into v_question_id from final_question
        where 'r' || id = p_item and approved_at is null
            and id = (select max(id) from final_question) for update;
    if not found then
        raise exception '% is not the card that waits for your final yes now', p_item;
    end if;
    if not p_approved then
        raise exception 'This card takes only a yes. Don''t approve it, and the row stays open.';
    end if;
    select name into v_unfinished from story_state where not finished
        order by job_id limit 1;
    if found then
        raise exception 'The story "%" is not finished yet. You can answer when it has finished.', v_unfinished;
    end if;
    update final_question set approved_by_id = p_person_id, approved_at = now()
        where id = v_question_id;
end $$;

grant select on factory.final_question, factory.newest_merge,
    factory.awaiting_final_yes to factory_owner, factory_runner;
grant execute on function factory.approve_row, factory.decide to factory_owner;
