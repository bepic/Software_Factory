import os
import secrets
from dataclasses import dataclass

import psycopg
import pytest
from project import Factory
from psycopg import sql
from psycopg.conninfo import make_conninfo

from factory import ledger
from factory.migrate import LoginAddresses, set_up_ledger

SERVER = os.environ.get(
    "FACTORY_TEST_ADMIN_URL", "postgresql://postgres:test@127.0.0.1:5434/postgres"
)

STORY_BODY = {
    "criteria": ["A proposal is stored as pending"],
    "demoable": True,
    "before": "Nothing is stored",
    "after": "The proposal is stored",
}


@dataclass(frozen=True)
class TestLedger:
    __test__ = False

    admin_address: str
    logins: LoginAddresses


@pytest.fixture
def test_ledger():
    """A new database with logins of its own, removed afterwards."""
    suffix = secrets.token_hex(4)
    database = f"factory_test_{suffix}"
    users = {role: f"{role}_{suffix}" for role in ("owner", "runner", "agent")}
    with psycopg.connect(SERVER, autocommit=True) as server:
        server.execute(sql.SQL("create database {}").format(sql.Identifier(database)))
        addresses = {
            role: make_conninfo(SERVER, dbname=database, user=user, password=user)
            for role, user in users.items()
        }
        admin_address = make_conninfo(SERVER, dbname=database)
        try:
            yield TestLedger(admin_address, LoginAddresses(**addresses))
        finally:
            server.execute(
                sql.SQL("drop database {} with (force)").format(
                    sql.Identifier(database)
                )
            )
            for user in users.values():
                server.execute(
                    sql.SQL("drop role if exists {}").format(sql.Identifier(user))
                )


@pytest.fixture
def logins(test_ledger):
    set_up_ledger(test_ledger.admin_address, test_ledger.logins)
    return test_ledger.logins


@pytest.fixture
def owner(logins):
    with ledger.connect(logins.owner) as connection:
        yield connection


@pytest.fixture
def runner(logins):
    with ledger.connect(logins.runner) as connection:
        yield connection


@pytest.fixture
def agent(logins):
    with ledger.connect(logins.agent) as connection:
        yield connection


@pytest.fixture
def person_id(owner):
    return ledger.register_entity(owner, "person", "Test owner")


@pytest.fixture
def architect_id(owner):
    return ledger.find_entity(owner, "agent", "architect")


@pytest.fixture
def planning_run_id(owner, runner, architect_id):
    workstream_id = ledger.register_entity(owner, "workstream", "Factory")
    return ledger.start_run(
        runner,
        agent_id=architect_id,
        subject_id=workstream_id,
        stage="planning",
        tool="claude",
        model="test-model",
        billing="subscription",
    )


@pytest.fixture
def story_id(owner, person_id):
    """An approved story, which has one queued job."""
    draft = ledger.Draft("story", "Store a proposal", STORY_BODY, "First story")
    proposal_id = ledger.propose_as_person(owner, person_id, draft)
    version_id = ledger.approve_proposal(owner, proposal_id, person_id)
    return owner.execute(
        "select entity_id from factory.entity_version where id = %s", [version_id]
    ).fetchone()[0]


@pytest.fixture
def factory(tmp_path, runner, owner, person_id):
    return Factory(tmp_path, runner, owner, person_id)


@pytest.fixture
def story(owner, person_id, factory):
    """A story that needs no demo, so it can run from start to merge."""
    body = {"criteria": ["Adds"], "demoable": False, "before": "No", "after": "Yes"}
    draft = ledger.Draft("story", "Add numbers", body, "Needed")
    proposal_id = ledger.propose_as_person(owner, person_id, draft)
    ledger.approve_proposal(owner, proposal_id, person_id)
    return factory
