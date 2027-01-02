-- The owner can untie a project from its repo. The next good start remembers another.

alter table factory.project_repository
    add column forgotten_at timestamptz,
    drop constraint project_repository_pkey,
    drop constraint project_repository_first_commit_key;
create unique index one_repo_per_project on factory.project_repository (project_id)
    where forgotten_at is null;
create unique index one_project_per_repo on factory.project_repository (first_commit)
    where forgotten_at is null;

create function factory.forget_repository(p_project text) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    -- A call without a name would otherwise mean the only project.
    v_project_id bigint := find_project(coalesce(p_project, ''));
    v_unfinished text;
begin
    if not exists (select from project_repository
                   where project_id = v_project_id and forgotten_at is null) then
        raise exception 'No repo is remembered for "%".', p_project;
    end if;
    -- The branch and files of such a story are in the old repo.
    select string_agg('"' || name || '"', ', ' order by story_id) into v_unfinished
        from story_state where not finished and project_of(story_id) = v_project_id;
    if v_unfinished is not null then
        raise exception '% must be finished first.', v_unfinished;
    end if;
    -- Not now(), because a story can finish while this operation begins.
    update project_repository set forgotten_at = clock_timestamp()
        where project_id = v_project_id and forgotten_at is null;
end $$;

-- As before, but a forgotten repo doesn't count.
create or replace function factory.remember_repository(
    p_project text, p_first_commit text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint := find_project(p_project);
begin
    insert into project_repository (project_id, first_commit)
        values (v_project_id, p_first_commit) on conflict do nothing;
    -- The runner checks this first, but another start can come in between.
    if not exists (select from project_repository where project_id = v_project_id
                   and first_commit = p_first_commit and forgotten_at is null) then
        raise exception 'The repo of "%" can''t be used yet. Another start has just remembered a repo. Start again.',
            p_project;
    end if;
end $$;

-- As before, but a forgotten repo of Factory doesn't count.
create or replace function factory.add_project(p_name text) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
declare
    v_project_id bigint;
begin
    -- Otherwise a mistyped address could claim Factory's repo for the new project.
    if not exists (select from project_repository
                   where project_id = find_project('Factory')
                       and forgotten_at is null) then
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

grant execute on function factory.forget_repository to factory_owner;
