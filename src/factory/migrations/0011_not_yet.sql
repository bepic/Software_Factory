-- A row runs to its end without a stop at each demo. The owner can answer its card with
-- "not yet" and a note.

-- Rows from before this update still stop at each demo.
alter table factory.row_place
    add column stops_at_demo boolean not null default true;
alter table factory.row_place alter column stops_at_demo set default false;

-- Each time the owner answered a card with "not yet". The card stays open.
create table factory.not_yet (
    id bigint generated always as identity primary key,
    question_id bigint not null references factory.final_question,
    note text not null check (note <> ''),
    said_by_id bigint not null references factory.entity,
    said_at timestamptz not null default now()
);

-- As before, but a no to a final yes is kept as a "not yet".
create or replace function factory.decide(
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
    select name into v_unfinished from story_state where not finished
        order by job_id limit 1;
    if found then
        raise exception 'The story "%" is not finished yet. You can answer when it has finished.', v_unfinished;
    end if;
    if p_approved then
        update final_question set approved_by_id = p_person_id, approved_at = now()
            where id = v_question_id;
        return;
    end if;
    if coalesce(p_reason, '') !~ '\S' then
        raise exception '"Not yet" needs a note that says what is wrong.';
    end if;
    insert into not_yet (question_id, note, said_by_id)
        values (v_question_id, p_reason, p_person_id);
end $$;

grant select on factory.not_yet to factory_owner, factory_runner;
