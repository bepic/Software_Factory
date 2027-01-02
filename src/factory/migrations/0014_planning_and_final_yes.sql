-- Rows and the final yes are only about the project Factory.

-- As before, but only for Factory: main right after its newest merge.
create or replace view factory.newest_merge as
select verdict.evidence ->> 'main_version' as version
from factory.verdict
join factory.job on job.id = verdict.job_id
join factory.entity story on story.id = job.story_id
join factory.entity project on project.id = story.project_id
where verdict.evidence ? 'main_version' and project.name = 'Factory'
order by verdict.id desc limit 1;

-- As before, but a row takes only stories of Factory.
create or replace function factory.approve_row(p_items text[], p_person_id bigint)
returns text[]
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_item text;
    v_project text;
begin
    lock table row_place in exclusive mode;
    select given.item, project.name into v_item, v_project
        from unnest(p_items) with ordinality as given (item, place)
        join proposal on 'p' || proposal.id = given.item
        join entity project on project.id = proposal.project_id
        where proposal.kind = 'story' and proposal.state = 'pending'
            and project.name <> 'Factory'
        order by given.place limit 1;
    if found then
        raise exception '% belongs to the project "%". Rows work only in the project Factory for now. Approve it alone with: factory approve %',
            v_item, v_project, v_item;
    end if;
    if exists (select from row_place join story_state using (story_id)
               where needs_final_yes and (not finished or story_id in (
                   select story_id from awaiting_final_yes))) then
        raise exception 'another row is open until all its stories finish or end, and you give your final yes to those that were merged';
    end if;
    return approve_stories_of_row(p_items, p_person_id);
end $$;

-- As before, but the card waits only for stories of Factory.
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
    select name into v_unfinished from story_state
        where not finished and project_of(story_id) = find_project('Factory')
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
