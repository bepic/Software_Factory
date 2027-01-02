"""The update changes what the ledger looks up and refuses, but no row.

The tests stop at the update itself, so later ones can't break them.
"""

from importlib.resources import files

import psycopg
import pytest
from old_ledger import (
    OldLedger,
    fill,
    list_columns,
    read_columns,
    read_functions,
    read_rows,
    update_to,
)
from psycopg.types.json import Jsonb

BEFORE = "0013_own_project.sql"
UPDATE = "0014_planning_and_final_yes.sql"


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
    """Fill a ledger from before the update with everything the update could touch.

    There are an answered card, an open card with a "not yet", a row that is half
    built, stories outside a row in many states, notes and costs.
    """
    update(BEFORE)
    old = OldLedger(admin)
    names = ("Half built, merged", "Half built, next")
    old.add("story", names[0])
    old.merge_next("main 0")
    fill(old)
    old.add("story", names[1])
    # No command opens a row beside an open card. This is one from before the final yes.
    admin.execute(
        "insert into factory.row_place "
        "(story_id, row_number, position, needs_final_yes, stops_at_demo) "
        "values (%s, 3, 1, false, true), (%s, 3, 2, false, true)",
        [old.find("story", name) for name in names],
    )
    rows = read_columns(admin, list_columns(admin))
    assert [table for table in rows if not rows[table]] == []
    answered = [card["approved_at"] is not None for card in rows["final_question"]]
    assert sorted(answered) == [False, True]
    return old


def end_unfinished_stories(old):
    """End every open story without a merge, so that the card can be answered."""
    old.call("record_drift", Jsonb([]))
    while job_id := old.call("claim_job", "old runner", None):
        old.finish(job_id, "waiting_on_owner", if_approved="building")
    for job in read_rows(old.connection, "job", ["id", "state"]):
        if job["state"] in ("blocked", "waiting_on_owner"):
            old.call("answer_job", job["id"], old.person_id, False, "No")


def test_the_update_changes_no_row_and_the_open_card_takes_a_yes(admin, update):
    """A row is changed, or the open card gets a new number, version or no yes."""
    old = fill_old_ledger(admin, update)
    columns = list_columns(admin)
    rows = read_columns(admin, columns)
    [card] = [one for one in rows["final_question"] if one["approved_at"] is None]
    assert [note["question_id"] for note in rows["not_yet"]] == [card["id"]]

    assert update(UPDATE) == [UPDATE]

    assert list_columns(admin) == columns
    assert read_columns(admin, columns) == rows

    end_unfinished_stories(old)
    old.call("decide", f"r{card['id']}", old.person_id, True, None)
    cards = read_rows(admin, "final_question", ["id", "version", "approved_at"])
    assert len(cards) == 2, "A new card has appeared"
    [answered] = [one for one in cards if one["id"] == card["id"]]
    assert answered["version"] == card["version"]
    assert answered["approved_at"] is not None


def test_an_update_that_fails_leaves_the_ledger_as_it_was(admin, update):
    """The update saves a part of its work before it is done."""
    path = files("factory").joinpath("migrations", UPDATE)
    assert path.is_file(), f"There is no update {UPDATE}"
    fill_old_ledger(admin, update)

    def read_everything():
        columns = list_columns(admin)
        return columns, read_columns(admin, columns), read_functions(admin)

    before = read_everything()

    # It fails after its last step, when there is the most to undo.
    with pytest.raises(psycopg.errors.DivisionByZero):
        update(UPDATE, added_sql="select 1 / 0;")

    assert read_everything() == before
