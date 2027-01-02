"""The update gives every flag a project and a time, and changes nothing else.

The tests of the update stop at the update itself, so later ones can't break them.
"""

from importlib.resources import files

import psycopg
import pytest
from old_ledger import (
    PROJECT_UPDATE,
    OldLedger,
    fill,
    list_columns,
    read_columns,
    read_derived,
    read_functions,
    read_rows,
    update_to,
)
from psycopg.types.json import Jsonb
from second_project import start_factory

from factory.workspace import run_git

OWN_PROJECT_UPDATE = "0013_own_project.sql"
OLD_FLAG = {"id", "story_id", "detail", "found_at", "resolved_at"}


@pytest.fixture
def admin(test_ledger):
    with psycopg.connect(test_ledger.admin_address, autocommit=True) as connection:
        yield connection


@pytest.fixture
def update(test_ledger, tmp_path, monkeypatch):
    """Update the ledger as far as asked, and return the names of the updates."""

    def apply(last, added_sql=""):
        return update_to(last, test_ledger, tmp_path, monkeypatch, added_sql)

    return apply


def fill_old_ledger(admin, update):
    """Fill a ledger from before the update, also with what the update could touch.

    There are merged, blocked and ended stories, an open and a cleared flag, and a step
    whose runner was stopped.
    """
    update(PROJECT_UPDATE)
    old = OldLedger(admin)
    fill(old)
    moved = "The branch has moved"
    query = "select story_id from factory.drift_flag where detail = %s"
    still_found = {"story_id": old.read_value(query, moved), "detail": moved}
    old.call("record_drift", Jsonb([still_found]))
    old.add("story", "Interrupted")
    job_id, story_id = old.claim()
    old.start_run("architect", story_id, "architecture_check", job_id)

    rows = read_columns(admin, list_columns(admin))
    assert [table for table in rows if not rows[table]] == []
    assert {"claimed", "blocked", "failed"} <= {job["state"] for job in rows["job"]}
    cleared = [flag["resolved_at"] is not None for flag in rows["drift_flag"]]
    assert sorted(cleared) == [False, True]


def find_time_column(connection):
    """Return the name of the column that says when a flag was last found."""
    added = set(list_columns(connection)["drift_flag"]) - OLD_FLAG
    assert "project_id" in added, f"A flag has no project_id, only {added}"
    others = added - {"project_id"}
    assert len(others) == 1, f"Not one more new column in drift_flag: {others}"
    return others.pop()


def test_the_update_only_adds_two_columns_to_the_flags(admin, update):
    """The update changes, loses or adds a row, or something the page shows."""
    fill_old_ledger(admin, update)
    old_columns = list_columns(admin)
    old_rows, old_derived = read_columns(admin, old_columns), read_derived(admin)

    assert update(OWN_PROJECT_UPDATE) == [OWN_PROJECT_UPDATE]

    added = {"project_id", find_time_column(admin)}
    new_columns = list_columns(admin)
    assert set(new_columns.pop("drift_flag")) == OLD_FLAG | added
    assert new_columns == {
        table: names for table, names in old_columns.items() if table != "drift_flag"
    }
    assert read_columns(admin, old_columns) == old_rows
    assert read_derived(admin) == old_derived


def test_every_old_flag_gets_factory_and_its_first_time(admin, update):
    """A cleared flag has no project, or a flag seems to be found at the update."""
    fill_old_ledger(admin, update)

    assert update(OWN_PROJECT_UPDATE) == [OWN_PROJECT_UPDATE]

    last_found = find_time_column(admin)
    project_id = admin.execute(
        "select id from factory.entity where kind = 'project' and name = 'Factory'"
    ).fetchone()[0]
    flags = read_rows(admin, "drift_flag", ["project_id", "found_at", last_found])
    assert len(flags) == 2
    for flag in flags:
        assert flag["project_id"] == project_id
        assert flag[last_found] == flag["found_at"]


def test_an_update_that_fails_leaves_the_ledger_as_it_was(admin, update):
    """The update saves a part of its work before it is done."""
    path = files("factory").joinpath("migrations", OWN_PROJECT_UPDATE)
    assert path.is_file(), f"There is no update {OWN_PROJECT_UPDATE}"
    fill_old_ledger(admin, update)

    def read_everything():
        columns = list_columns(admin)
        return columns, read_columns(admin, columns), read_functions(admin)

    before = read_everything()

    # It fails after its last step, when there is the most to undo.
    with pytest.raises(psycopg.errors.DivisionByZero):
        update(OWN_PROJECT_UPDATE, added_sql="select 1 / 0;")

    assert read_everything() == before


def test_a_flag_that_is_found_again_gets_the_new_time(factory, logins):
    """The last time stays at the first one, or each start adds another flag."""
    last_found = find_time_column(factory.runner)
    run_git(factory.repository, "branch", "story-999")

    start_factory(factory, logins)
    [first] = factory.read("select * from factory.drift_flag")
    start_factory(factory, logins)
    [again] = factory.read("select * from factory.drift_flag")

    assert again[last_found] > first[last_found]
    assert again | {last_found: None} == first | {last_found: None}
