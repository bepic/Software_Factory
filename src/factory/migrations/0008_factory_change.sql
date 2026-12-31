-- Each time the factory starts with other files of its own than before.

create table factory.factory_change (
    id bigint generated always as identity primary key,
    recorded_at timestamptz not null default now(),
    fingerprint text not null check (fingerprint <> ''),
    -- Empty if no commit on the main branch has exactly these files.
    commit_sha text check (commit_sha <> ''),
    -- Empty if the search for it failed.
    name text check (name <> '')
);

create function factory.record_factory_change(
    p_fingerprint text, p_commit_sha text, p_name text
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    if p_fingerprint = (select fingerprint from factory_change
                        order by id desc limit 1) then
        raise exception 'This change is already the newest one';
    end if;
    insert into factory_change (fingerprint, commit_sha, name)
        values (p_fingerprint, p_commit_sha, p_name);
end $$;

grant select on factory.factory_change to factory_owner, factory_runner;
grant execute on function factory.record_factory_change to factory_runner;
