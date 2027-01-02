-- Which repo belongs to each project, recognized by its very first commit.

create table factory.project_repository (
    project_id bigint primary key references factory.entity,
    -- Two projects in one repo would change the same code.
    first_commit text not null unique check (first_commit ~ '^[0-9a-f]{40,64}$')
);

-- Does nothing if the project already has this repo.
create function factory.remember_repository(p_project text, p_first_commit text)
returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_project);
begin
    insert into project_repository (project_id, first_commit)
        values (v_project_id, p_first_commit) on conflict do nothing;
    -- The runner checks this first, but another start can come in between.
    if not exists (select from project_repository where project_id = v_project_id
                   and first_commit = p_first_commit) then
        raise exception 'The repo of "%" can''t be used yet. Another start has just remembered a repo. Start again.',
            p_project;
    end if;
end $$;

grant select on factory.project_repository to factory_owner, factory_runner;
grant execute on function factory.remember_repository to factory_runner;
