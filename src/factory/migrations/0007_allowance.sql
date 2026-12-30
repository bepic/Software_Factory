-- How full the owner's Claude allowance is, each time Claude reports it.

create table factory.allowance (
    id bigint generated always as identity primary key,
    run_id bigint not null references factory.run,
    reported_at timestamptz not null default now(),
    -- The used amounts are shares: 0.07 means 7%. An allowance that Claude left out
    -- of its report is empty.
    five_hour_used double precision,
    five_hour_resets_at timestamptz,
    seven_day_used double precision,
    seven_day_resets_at timestamptz,
    check (num_nulls(five_hour_used, five_hour_resets_at) in (0, 2)),
    check (num_nulls(seven_day_used, seven_day_resets_at) in (0, 2)),
    check (num_nonnulls(five_hour_used, seven_day_used) > 0)
);

create function factory.record_allowance(
    p_run_id bigint, p_five_hour_used double precision,
    p_five_hour_resets_at timestamptz, p_seven_day_used double precision,
    p_seven_day_resets_at timestamptz
) returns void
language plpgsql security definer set search_path = factory, pg_temp as $$
begin
    perform require_running(p_run_id);
    insert into allowance (run_id, five_hour_used, five_hour_resets_at,
                           seven_day_used, seven_day_resets_at)
        values (p_run_id, p_five_hour_used, p_five_hour_resets_at,
                p_seven_day_used, p_seven_day_resets_at);
end $$;

grant select on factory.allowance to factory_owner, factory_runner;
grant execute on function factory.record_allowance to factory_runner;
