"""The update adds two operations for the owner, and changes no row.

The tests stop at the update itself, so later ones can't break them.
"""

from importlib.resources import files

import psycopg
import pytest
from old_ledger import list_columns, read_columns, read_functions, update_to
from test_one_project_update import fill_old_ledger

BEFORE = "0015_project_repository.sql"
UPDATE = "0016_add_project.sql"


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


def fill_ledger(admin, update):
    """Fill a ledger from before the update with work in every state."""

    def update_and_remember(_last):
        update(BEFORE)
        remember = "select factory.remember_repository('Factory', %s)"
        admin.execute(remember, ["a" * 40])

    fill_old_ledger(admin, update_and_remember)
    path = files("factory").joinpath("migrations", UPDATE)
    assert path.is_file(), f"There is no update {UPDATE}"


def list_allowed(admin):
    """Return each operation with each login that can use it."""
    rows = admin.execute(
        "select proname, role from pg_proc, "
        "unnest(array['factory_owner', 'factory_runner', 'factory_agent']) role "
        "where pronamespace = 'factory'::regnamespace "
        "and has_function_privilege(role, pg_proc.oid, 'execute')"
    )
    return set(rows.fetchall())


def test_the_update_only_adds_two_operations_for_the_owner(admin, update):
    """An old row is changed, or an agent or the runner can add a project."""
    fill_ledger(admin, update)
    columns, allowed = list_columns(admin), list_allowed(admin)
    rows = read_columns(admin, columns)

    assert update(UPDATE) == [UPDATE]

    assert list_columns(admin) == columns
    assert read_columns(admin, columns) == rows
    added = {("add_project", "factory_owner"), ("remove_project", "factory_owner")}
    assert list_allowed(admin) == allowed | added


def test_an_update_that_fails_leaves_the_ledger_as_it_was(admin, update):
    """The update saves a part of its work before it is done."""
    fill_ledger(admin, update)

    def read_everything():
        columns = list_columns(admin)
        return columns, read_columns(admin, columns), read_functions(admin)

    before = read_everything()

    # It fails after its last step, when there is the most to undo.
    with pytest.raises(psycopg.errors.DivisionByZero):
        update(UPDATE, added_sql="select 1 / 0;")

    assert read_everything() == before
