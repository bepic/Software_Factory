-- Every piece of work belongs to one project. All work so far belongs to Factory.

insert into factory.entity (kind, name) values ('project', 'Factory')
    on conflict (kind, name) do nothing;

alter table factory.entity add column project_id bigint references factory.entity;
alter table factory.proposal add column project_id bigint references factory.entity;

update factory.entity set project_id = project.id
    from (select id from factory.entity
          where kind = 'project' and name = 'Factory') project
    where kind not in ('person', 'agent', 'project');
update factory.proposal set project_id = project.id
    from factory.entity project
    where project.kind = 'project' and project.name = 'Factory';

alter table factory.entity add constraint work_has_a_project
    check ((kind in ('person', 'agent', 'project')) = (project_id is null));
alter table factory.proposal alter column project_id set not null;

create function factory.refuse_project_change() returns trigger
language plpgsql as $$
begin
    raise exception '"%" can''t move to another project', old.name;
end $$;

create trigger project_is_fixed before update on factory.entity
    for each row when (old.project_id is distinct from new.project_id)
    execute function factory.refuse_project_change();
create trigger project_is_fixed before update on factory.proposal
    for each row when (old.project_id is distinct from new.project_id)
    execute function factory.refuse_project_change();

-- Internal helpers, granted to no login ------------------------------------

-- A project counts as its own, so that it can be a parent.
create function factory.project_of(p_entity_id bigint) returns bigint
language sql stable set search_path = factory, pg_temp as $$
    select case when kind = 'project' then id else project_id end
    from entity where id = p_entity_id
$$;

-- Null if there are several, because then nobody may guess.
create function factory.only_project() returns bigint
language sql stable set search_path = factory, pg_temp as $$
    select min(id) from entity where kind = 'project' having count(*) = 1
$$;

create function factory.refuse_other_projects(
    p_project_id bigint, p_kind text, p_name text, p_source_version_ids bigint[],
    p_part_of_id bigint
) returns void
language plpgsql stable set search_path = factory, pg_temp as $$
declare
    v_other entity;
begin
    select * into v_other from entity
        where id = p_part_of_id and project_of(id) <> p_project_id;
    if found then
        raise exception 'The % "%" belongs to another project. Choose a parent in this project.',
            v_other.kind, v_other.name;
    end if;
    select entity.* into v_other
        from entity_version version join entity on entity.id = version.entity_id
        where version.id = any(p_source_version_ids)
            and entity.project_id <> p_project_id
        order by version.id limit 1;
    if found then
        raise exception 'The % "%" belongs to another project. Build only on this project''s work.',
            v_other.kind, v_other.name;
    end if;
    -- Otherwise the proposal would replace the other project's work.
    if exists (select from entity where kind = p_kind and name = p_name
                   and project_id <> p_project_id) then
        raise exception 'Another project already has a % named "%". Choose another name.',
            p_kind, p_name;
    end if;
end $$;

-- As before, but it finds the project and keeps the projects apart.
create or replace function factory.store_proposal(
    p_proposed_by_id bigint, p_run_id bigint, p_kind text, p_name text,
    p_body jsonb, p_reason text, p_source_version_ids bigint[], p_part_of_id bigint
) returns bigint
language plpgsql set search_path = factory, pg_temp as $$
declare
    v_proposal_id bigint;
    v_current_version_id bigint;
    v_project_id bigint;
begin
    if p_run_id is not null then
        -- Only the run counts, so an agent can't choose a project with a parent.
        select project_of(subject_id) into v_project_id from run where id = p_run_id;
    else
        v_project_id := coalesce(
            project_of(p_part_of_id),
            (select project_id from entity where kind = p_kind and name = p_name),
            only_project());
        if v_project_id is null then
            raise exception 'The ledger has several projects. Name a parent, so that the project is clear.';
        end if;
    end if;
    perform refuse_other_projects(v_project_id, p_kind, p_name,
                                  p_source_version_ids, p_part_of_id);
    select version.id into v_current_version_id
        from entity_version version join entity on entity.id = version.entity_id
        where entity.kind = p_kind and entity.name = p_name
        order by version.number desc limit 1;
    insert into proposal (kind, name, body, reason, part_of_id, project_id,
                          replaces_version_id, proposed_by_id, run_id)
        values (p_kind, p_name, p_body, p_reason, p_part_of_id, v_project_id,
                v_current_version_id, p_proposed_by_id, p_run_id)
        returning id into v_proposal_id;
    insert into proposal_source (proposal_id, version_id)
        select distinct v_proposal_id, unnest(p_source_version_ids);
    return v_proposal_id;
end $$;

-- Owner operations ---------------------------------------------------------

-- As before, but a workstream gets the project, and there is no second project.
create or replace function factory.register_entity(p_kind text, p_name text)
returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_entity_id bigint;
    v_project_id bigint;
begin
    if p_kind = 'project' then
        raise exception 'A second project can''t be added yet. The factory works only in the project Factory.';
    end if;
    if p_kind not in ('workstream', 'person', 'agent') then
        raise exception 'a % must be proposed and approved', p_kind;
    end if;
    if p_kind = 'workstream' then
        v_project_id := only_project();
        if v_project_id is null then
            raise exception 'The ledger has several projects. A workstream can''t be added yet, because its project isn''t clear.';
        end if;
    end if;
    insert into entity (kind, name, project_id) values (p_kind, p_name, v_project_id)
        returning id into v_entity_id;
    return v_entity_id;
end $$;

-- As before, but a new item gets the project of its proposal.
create or replace function factory.approve_proposal(
    p_proposal_id bigint, p_person_id bigint
) returns bigint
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
        insert into entity (kind, name, project_id)
            values (v_proposal.kind, v_proposal.name, v_proposal.project_id)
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
