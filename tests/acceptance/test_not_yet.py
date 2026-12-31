"""The owner can answer the card of a finished row with "not yet" and a note."""

import psycopg
from final_yes import (
    ONE_QUESTION,
    approve,
    describe_not_yet,
    find_item,
    find_main,
    list_stories_on,
    read_card,
    read_card_of,
    refuse,
    say_yes_to,
    write_story_script,
)
from interruptions import run_to_the_end
from project import run_command
from psycopg import sql
from shown_page import ShownPage
from story_rows import describe, propose, read_home, start_row

NOTE = "The list is too long."


def finish_row(factory, logins):
    write_story_script(factory)
    start_row(factory, logins, "First", "Second", demoable=False)
    run_to_the_end(factory, logins)


def say_not_yet(factory, logins, item, note):
    result = run_command(factory, logins, "decline", item, note)
    assert result.returncode == 0, f'"Not yet" was refused: {result.stderr}'


def approve_outside(factory, logins):
    """Approve a story that is in no row, and has nothing to see."""
    item = propose(factory, "Outside", body=describe(demoable=False))
    approve(factory, logins, item)


def read_whole_ledger(admin_address):
    """Return everything in the ledger as text, wherever it is stored."""
    with psycopg.connect(admin_address) as admin:
        tables = admin.execute(
            "select tablename from pg_tables where schemaname = 'factory'"
        ).fetchall()
        rows = []
        for (table,) in tables:
            query = sql.SQL("select entry::text from factory.{} entry")
            rows += admin.execute(query.format(sql.Identifier(table))).fetchall()
    return "\n".join(text for (text,) in rows)


def test_a_not_yet_shows_the_note_and_keeps_everything_else(factory, logins):
    """A "not yet" ends a story, closes the row, or takes the card or its yes away."""
    finish_row(factory, logins)
    card, item, jobs = read_card(factory), find_item(factory), factory.list_jobs()
    # The marks would be missing if the page took them for its own.
    note = "The <b>list</b> is too long."

    say_not_yet(factory, logins, item, note)

    # The command itself has written the page, because the factory isn't running.
    page = ShownPage(factory.config.status_page.read_text())
    answered = read_card_of(page)
    added = describe_not_yet(note)
    assert added in answered
    assert " ".join(answered.replace(added, "").split()) == card
    assert ONE_QUESTION in page.read_shown()
    assert factory.list_jobs() == jobs

    later = [propose(factory, "Third"), propose(factory, "Fourth")]
    refuse(factory, logins, "row", *later)
    approve(factory, logins, item)
    assert say_yes_to("2 stories", find_main(factory)) in read_home(factory)


def test_a_not_yet_needs_a_note(factory, logins):
    """An empty "not yet" is kept, so nobody knows later what was wrong."""
    finish_row(factory, logins)
    card, item = read_card(factory), find_item(factory)

    for nothing in ([], [""], [" "]):
        refuse(factory, logins, "decline", item, *nothing)
        assert read_card(factory) == card

    say_not_yet(factory, logins, item, NOTE)
    assert describe_not_yet(NOTE) in read_card(factory)


def test_a_not_yet_is_refused_while_another_story_is_unfinished(factory, logins):
    """A "not yet" is taken when a yes isn't, or an answered card counts too early."""
    finish_row(factory, logins)
    item = find_item(factory)
    say_not_yet(factory, logins, item, NOTE)
    approve_outside(factory, logins)

    assert "1 story is queued. Nothing waits for you." in read_home(factory)
    assert "Outside" in refuse(factory, logins, "decline", item, "Too slow")
    assert "Too slow" not in read_card(factory)


def test_the_next_card_starts_without_the_note(factory, logins, test_ledger):
    """The new version seems to be turned down already, or the note is lost."""
    finish_row(factory, logins)
    old_item = find_item(factory)
    say_not_yet(factory, logins, old_item, NOTE)
    approve_outside(factory, logins)
    run_to_the_end(factory, logins)

    card = read_card(factory)
    assert find_item(factory) != old_item
    assert NOTE not in card
    assert "Not yet. Your note:" not in card
    assert list_stories_on(card) == "1. First 2. Second Also in this version: Outside"
    assert NOTE in read_whole_ledger(test_ledger.admin_address)

    # The old number takes neither answer now.
    refuse(factory, logins, "decline", old_item, "Too slow")
    refuse(factory, logins, "approve", old_item)
    assert read_card(factory) == card
