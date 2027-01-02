"""The update adds one empty column and one operation for the owner, and changes no row.

The tests stop at the update itself, so later ones can't break them.
"""

from importlib.resources import files

import psycopg
import pytest
from old_ledger import list_columns, read_columns, read_functions, update_to
from test_add_project_update import list_allowed
from test_one_project_update import fill_old_ledger

BEFORE = "0016_add_project.sql"
UPDATE = "0017_forget_repository.sql"
TABLE = "project_repository"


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
    """Fill a ledger from before the update. It remembers the repos of two projects."""

    def update_and_remember(_last):
        update(BEFORE)
        remember = "select factory.remember_repository(%s, %s)"
        admin.execute(remember, ["Factory", "a" * 40])

    fill_old_ledger(admin, update_and_remember)
    # Only now, because the older operations work with a single project.
    admin.execute("select factory.add_project('Garden')")
    admin.execute("select factory.remember_repository('Garden', %s)", ["b" * 40])
    path = files("factory").joinpath("migrations", UPDATE)
    assert path.is_file(), f"There is no update {UPDATE}"


def test_the_update_only_adds_an_empty_column_and_an_operation(admin, update):
    """A remembered repo is changed or forgotten, or an agent can forget one."""
    fill_ledger(admin, update)
    columns, allowed = list_columns(admin), list_allowed(admin)
    rows = read_columns(admin, columns)
    assert len(rows[TABLE]) == 2

    assert update(UPDATE) == [UPDATE]

    assert read_columns(admin, columns) == rows
    new_columns = list_columns(admin)
    added = [name for name in new_columns[TABLE] if name not in columns[TABLE]]
    assert len(added) == 1, added
    assert new_columns == columns | {TABLE: [*columns[TABLE], *added]}
    assert read_columns(admin, {TABLE: added}) == {TABLE: [{added[0]: None}] * 2}
    assert list_allowed(admin) == allowed | {("forget_repository", "factory_owner")}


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
