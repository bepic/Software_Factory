import psycopg
import pytest

from factory import ledger
from factory.migrate import (
    LoginAddresses,
    UnsafeServer,
    refuse_ignored_passwords,
    set_up_ledger,
)

ALLOWED = {
    "factory_owner": {
        "add_example_outcome",
        "add_project",
        "answer_job",
        "approve_proposal",
        "approve_row",
        "decide",
        "forget_repository",
        "job_context",
        "mark_viewed",
        "propose_as_person",
        "register_entity",
        "reject_proposal",
        "remove_project",
    },
    "factory_runner": {
        "claim_job",
        "finish_run",
        "job_context",
        "record_allowance",
        "record_drift",
        "record_example_result",
        "record_factory_change",
        "record_result",
        "record_tool_call",
        "record_usage",
        "remember_repository",
        "requeue_interrupted_jobs",
        "start_run",
        "store_example_test",
        "wait_for_limit",
    },
    "factory_agent": {"job_context", "propose", "write_note"},
}


@pytest.mark.parametrize("role", ALLOWED)
def test_each_login_can_run_only_its_own_operations(owner, role):
    rows = owner.execute(
        "select proname from pg_proc where pronamespace = 'factory'::regnamespace "
        "and has_function_privilege(%s, oid, 'execute')",
        [role],
    ).fetchall()
    assert {name for (name,) in rows} == ALLOWED[role]


@pytest.mark.parametrize("role", ALLOWED)
def test_no_login_can_write_to_a_table_directly(owner, role):
    writable = owner.execute(
        "select relname from pg_class where relnamespace = 'factory'::regnamespace "
        "and relkind = 'r' "
        "and has_table_privilege(%s, oid, 'insert, update, delete, truncate')",
        [role],
    ).fetchall()
    assert writable == []


def test_an_agent_cannot_approve_its_own_proposal(agent, planning_run_id, person_id):
    draft = ledger.Draft("decision", "Mine", {"text": "Trust me"}, "Because")
    proposal_id = ledger.propose(agent, planning_run_id, draft)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ledger.approve_proposal(agent, proposal_id, person_id)


@pytest.mark.parametrize(
    "table",
    [
        "example_outcome",
        "proposal",
        "proposal_source",
        "drift_flag",
        "factory_change",
        "final_question",
    ],
)
def test_an_agent_cannot_read_hidden_tables(agent, table):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        agent.execute(f"select * from factory.{table}")


def test_the_runner_can_read_example_outcomes(owner, runner, person_id):
    draft = ledger.Draft("epic", "Decisions", {"text": "Track them"}, "First epic")
    ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, draft), person_id
    )
    epic_id = owner.execute(
        "select id from factory.entity where kind = 'epic'"
    ).fetchone()[0]
    ledger.add_example_outcome(owner, epic_id, person_id, "I can see who approved it")

    outcomes = runner.execute("select outcome from factory.example_outcome")
    assert outcomes.fetchall() == [("I can see who approved it",)]


def test_removing_a_project_without_a_name_keeps_factory(owner):
    """A missing name means the only project, so an unused Factory is deleted."""
    with pytest.raises(psycopg.errors.RaiseException, match="Factory can't be removed"):
        owner.execute("select factory.remove_project(null)")


def test_setting_up_twice_applies_nothing_new(test_ledger):
    first = set_up_ledger(test_ledger.admin_address, test_ledger.logins)
    second = set_up_ledger(test_ledger.admin_address, test_ledger.logins)

    assert first == [
        "0001_ledger.sql",
        "0002_runner.sql",
        "0003_agents.sql",
        "0004_status.sql",
        "0005_explanation.sql",
        "0006_limit_wait.sql",
        "0007_allowance.sql",
        "0008_factory_change.sql",
        "0009_row.sql",
        "0010_final_yes.sql",
        "0011_not_yet.sql",
        "0012_project.sql",
        "0013_own_project.sql",
        "0014_planning_and_final_yes.sql",
        "0015_project_repository.sql",
        "0016_add_project.sql",
        "0017_forget_repository.sql",
    ]
    assert second == []


def test_shared_logins_are_refused(test_ledger):
    owner = test_ledger.logins.owner
    shared = LoginAddresses(owner=owner, runner=test_ledger.logins.runner, agent=owner)

    with pytest.raises(ValueError, match="their own login"):
        set_up_ledger(test_ledger.admin_address, shared)


def test_a_server_that_ignores_passwords_is_refused(logins, monkeypatch):
    accept_anyone = psycopg.connect
    monkeypatch.setattr(
        "factory.migrate.psycopg.connect", lambda _address: accept_anyone(logins.owner)
    )

    with pytest.raises(UnsafeServer):
        refuse_ignored_passwords(logins)
