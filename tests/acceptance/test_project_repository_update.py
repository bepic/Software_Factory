"""The update adds a list of repos that only the runner fills, and changes no row.

The tests of the update stop at the update itself, so later ones can't break them.
"""

import re
from importlib.resources import files

import psycopg
import pytest
from old_ledger import list_columns, read_columns, read_functions, update_to
from test_interruption_documents import ROOT
from test_one_project_update import fill_old_ledger

BEFORE = "0014_planning_and_final_yes.sql"
UPDATE = "0015_project_repository.sql"
TABLE = "project_repository"
OPERATION = "remember_repository"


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
    """Fill a ledger that was last updated with the update before this one.

    It then holds merged, blocked and ended stories, an open card, flags and costs.
    """
    fill_old_ledger(admin, lambda _last: update(BEFORE))


def list_operations(admin):
    rows = admin.execute(
        "select proname from pg_proc where pronamespace = 'factory'::regnamespace"
    )
    return {name for (name,) in rows}


def test_the_update_only_adds_an_empty_table_and_an_operation(admin, update):
    """The update changes an old row, or adds more than the story says."""
    fill_ledger(admin, update)
    columns, operations = list_columns(admin), list_operations(admin)
    rows = read_columns(admin, columns)

    assert update(UPDATE) == [UPDATE]

    assert read_columns(admin, columns) == rows
    new_columns = list_columns(admin)
    assert new_columns.keys() - columns.keys() == {TABLE}
    added = new_columns.pop(TABLE)
    assert new_columns == columns
    assert read_columns(admin, {TABLE: added}) == {TABLE: []}
    assert list_operations(admin) - operations == {OPERATION}


def test_an_update_that_fails_leaves_the_ledger_as_it_was(admin, update):
    """The update saves a part of its work before it is done."""
    path = files("factory").joinpath("migrations", UPDATE)
    assert path.is_file(), f"There is no update {UPDATE}"
    fill_ledger(admin, update)

    def read_all():
        columns = list_columns(admin)
        return columns, read_columns(admin, columns), read_functions(admin)

    before = read_all()

    # It fails after its last step, when there is the most to undo.
    with pytest.raises(psycopg.errors.DivisionByZero):
        update(UPDATE, added_sql="select 1 / 0;")

    assert read_all() == before


@pytest.mark.usefixtures("logins")
def test_only_the_runner_can_remember_a_repo(admin):
    """An agent approves its own repo, or reads where the other projects are."""
    assert TABLE in list_columns(admin), f"There is no table {TABLE}"
    roles = admin.execute(
        "select role from pg_proc, "
        "unnest(array['factory_owner', 'factory_runner', 'factory_agent']) role "
        "where pronamespace = 'factory'::regnamespace and proname = %s "
        "and has_function_privilege(role, pg_proc.oid, 'execute')",
        [OPERATION],
    ).fetchall()
    assert roles == [("factory_runner",)]
    [(can_read,)] = admin.execute(
        "select has_any_column_privilege('factory_agent', %s, 'select')",
        [f"factory.{TABLE}"],
    )
    assert not can_read


def test_the_design_describes_the_remembered_repo():
    """The design doesn't say how a repo is recognized, or what a refusal means."""
    design = (ROOT / "docs/v1.md").read_text()
    sections = {text.partition("\n")[0]: text for text in design.split("\n## ")}
    assert f"\n| `{TABLE}` |" in sections["Data model"]
    failures = re.findall(r"^\|([^|]*)\|", sections["Failures"], re.MULTILINE)
    assert any(re.search(r"\brepo\b", failure) for failure in failures), failures
    lines = [line for line in design.splitlines() if not line.startswith("|")]
    assert "first commit" in " ".join(" ".join(lines).split())
