"""The update files all existing work under the project Factory, and changes nothing.

These tests stop at the update itself, so the updates of later stories can't break them.
"""

from importlib.resources import files

import psycopg
import pytest
from old_ledger import (
    BEFORE_PROJECTS,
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

NEW_COLUMN = "project_id"
WITHOUT_PROJECT = {"person", "agent", "project"}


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
    """Create a ledger from before the update, with something in every table."""
    update(BEFORE_PROJECTS)
    fill(OldLedger(admin))
    rows = read_columns(admin, list_columns(admin))
    assert [table for table in rows if not rows[table]] == []


def find_project(admin):
    """Return the only project, which must be called Factory."""
    projects = [
        row
        for row in read_rows(admin, "entity", ["id", "kind", "name", "created_at"])
        if row["kind"] == "project"
    ]
    assert [project["name"] for project in projects] == ["Factory"]
    return projects[0]


def test_the_update_only_adds_the_project_and_its_column(admin, update):
    """The update changes, loses or adds a row, card or step that it shouldn't."""
    fill_old_ledger(admin, update)
    old_columns = list_columns(admin)
    old_rows, old_derived = read_columns(admin, old_columns), read_derived(admin)

    assert update(PROJECT_UPDATE) == [PROJECT_UPDATE]

    new_columns = list_columns(admin)
    for table in ("entity", "proposal"):
        assert set(new_columns[table]) == {*old_columns[table], NEW_COLUMN}
        new_columns[table].remove(NEW_COLUMN)
    assert new_columns == old_columns
    new_rows = read_columns(admin, old_columns)
    new_rows["entity"].remove(find_project(admin))
    assert new_rows == old_rows
    assert read_derived(admin) == old_derived


def test_all_existing_work_gets_the_project(admin, update):
    """Work without a parent or a decided proposal is left out, or a person is not."""
    fill_old_ledger(admin, update)

    assert update(PROJECT_UPDATE) == [PROJECT_UPDATE]

    project_id = find_project(admin)["id"]
    entities = read_rows(admin, "entity", ["kind", "name", NEW_COLUMN])
    for entity in entities:
        expected = None if entity["kind"] in WITHOUT_PROJECT else project_id
        assert entity[NEW_COLUMN] == expected, entity
    kinds = {entity["kind"] for entity in entities}
    work = {"goal", "decision", "epic", "story", "rule", "workstream"}
    assert kinds == work | WITHOUT_PROJECT

    proposals = read_rows(admin, "proposal", ["name", "state", NEW_COLUMN])
    assert {row["state"] for row in proposals} == {"pending", "approved", "rejected"}
    assert [row for row in proposals if row[NEW_COLUMN] != project_id] == []


def test_a_project_factory_that_is_there_is_used(admin, update):
    """The update adds a second project Factory, or stops because there is one."""
    update(BEFORE_PROJECTS)
    old = OldLedger(admin)
    project_id = old.call("register_entity", "project", "Factory")
    workstream_id = old.call("register_entity", "workstream", "Main work")
    before = find_project(admin)

    assert update(PROJECT_UPDATE) == [PROJECT_UPDATE]

    assert find_project(admin) == before
    query = f"select {NEW_COLUMN} from factory.entity where id = %s"
    assert old.read_value(query, workstream_id) == project_id


def test_an_update_that_fails_leaves_the_ledger_as_it_was(admin, update):
    """The update saves a part of its work before it is done."""
    path = files("factory").joinpath("migrations", PROJECT_UPDATE)
    assert path.is_file(), f"There is no update {PROJECT_UPDATE}"
    fill_old_ledger(admin, update)

    def read_everything():
        columns = list_columns(admin)
        return columns, read_columns(admin, columns), read_functions(admin)

    before = read_everything()

    # It fails after its last step, when there is the most to undo.
    with pytest.raises(psycopg.errors.DivisionByZero):
        update(PROJECT_UPDATE, added_sql="select 1 / 0;")

    assert read_everything() == before
