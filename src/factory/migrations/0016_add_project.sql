-- The owner can add a project, and take it back while it is unused.

-- As before, but a new workstream belongs to Factory, also with several projects.
create or replace function factory.register_entity(p_kind text, p_name text)
returns bigint
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_entity_id bigint;
    v_project_id bigint;
begin
    if p_kind = 'project' then
        raise exception 'Add a project with: ./factory add-project "%"', p_name;
    end if;
    if p_kind not in ('workstream', 'person', 'agent') then
        raise exception 'a % must be proposed and approved', p_kind;
    end if;
    if p_kind = 'workstream' then
        v_project_id := find_project('Factory');
    end if;
    insert into entity (kind, name, project_id) values (p_kind, p_name, v_project_id)
        returning id into v_entity_id;
    return v_entity_id;
end $$;

-- Adds the project with a workstream of the same name.
create function factory.add_project(p_name text) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint;
begin
    -- Otherwise a mistyped address could claim Factory's repo for the new project.
    if not exists (select from project_repository
                   where project_id = find_project('Factory')) then
        raise exception 'The factory doesn''t remember its own repo yet. Run ./factory run once, then add the project.';
    end if;
    if coalesce(p_name, '') = '' or p_name ~ '^\.|[/\n\r]' then
        raise exception 'A project''s name can''t contain / or a line break, or start with a dot, because a folder gets this name. Choose another name.';
    end if;
    if exists (select from entity where kind = 'project' and name = p_name) then
        raise exception 'There is already a project named "%".', p_name;
    end if;
    if exists (select from entity where kind = 'workstream' and name = p_name) then
        raise exception 'There is already a workstream named "%". Choose another name for the project.', p_name;
    end if;
    insert into entity (kind, name) values ('project', p_name)
        returning id into v_project_id;
    insert into entity (kind, name, project_id)
        values ('workstream', p_name, v_project_id);
end $$;

-- The only operation that deletes something. A project with any history stays.
create function factory.remove_project(p_name text) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_name);
begin
    -- By id, because a call without a name can also mean Factory.
    if v_project_id = find_project('Factory') then
        raise exception 'The project Factory can''t be removed.';
    end if;
    -- Nothing new can point to the project between the check and the end.
    perform from entity where project_of(id) = v_project_id for update;
    -- All approved work began as a proposal.
    if exists (select from proposal where project_id = v_project_id)
        or exists (select from run where project_of(subject_id) = v_project_id) then
        raise exception '"%" has work in the ledger, so it stays. While you plan nothing for it, nothing runs for it.', p_name;
    end if;
    delete from drift_flag where project_id = v_project_id;
    delete from project_repository where project_id = v_project_id;
    delete from entity where project_id = v_project_id;
    delete from entity where id = v_project_id;
end $$;

grant execute on function factory.add_project, factory.remove_project to factory_owner;
