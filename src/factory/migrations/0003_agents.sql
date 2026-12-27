-- The five agents, and a record of each tool call they make.

insert into factory.entity (kind, name) values
    ('agent', 'planner'), ('agent', 'architect'), ('agent', 'test_writer'),
    ('agent', 'lead'), ('agent', 'reviewer')
    on conflict do nothing;

create table factory.tool_call (
    id bigint generated always as identity primary key,
    run_id bigint not null references factory.run,
    tool text not null check (tool <> ''),
    target text not null,
    -- No tool reports tokens per call. The size of what came back is what
    -- fills the agent's context, so it shows which calls are expensive.
    result_characters bigint not null check (result_characters >= 0),
    failed boolean not null,
    called_at timestamptz not null default now()
);
create index on factory.tool_call (run_id);

create function factory.record_tool_call(
    p_run_id bigint, p_tool text, p_target text, p_result_characters bigint,
    p_failed boolean
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_running(p_run_id);
    insert into tool_call (run_id, tool, target, result_characters, failed)
        values (p_run_id, p_tool, p_target, p_result_characters, p_failed);
end $$;

grant select on factory.tool_call to factory_owner, factory_runner;
grant execute on function factory.record_tool_call to factory_runner;
