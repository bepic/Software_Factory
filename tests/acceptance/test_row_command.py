"""`factory row` approves several new stories in one go, or none of them."""

import pytest
from final_yes import (
    ASK,
    approve,
    end_question,
    find_item,
    pass_demo,
    write_story_script,
)
from interruptions import run_to_the_end
from project import run_command
from story_rows import approve_row, describe, propose, read_heading, start_row
from test_story_path import add_story, bring_into_state

from factory import ledger

TABLES = ("proposal", "entity", "entity_version", "job")


def read_approvals(factory):
    return {
        name: factory.read(f"select * from factory.{name} order by id")
        for name in TABLES
    }


def assert_refused(factory, logins, *items):
    """Expect a readable refusal that approves nothing, and return its words."""
    before = read_approvals(factory)
    result = run_command(factory, logins, "row", *items)
    assert result.returncode != 0, f"This row was approved: {items}"
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
    assert read_approvals(factory) == before
    return result.stderr


def test_a_row_is_approved_in_the_order_given(factory, logins):
    """The order is that of the proposals, the text differs, or one effort is needed."""
    parents = []
    for name in ("Effort one", "Effort two"):
        item = propose(factory, name, "epic", {"text": "Why"})
        ledger.decide(factory.owner, item, factory.person_id, True)
        parents.append(ledger.find_entity(factory.owner, "epic", name))
    names = ["What is coming next", "Home starts with what waits", "What changed"]
    bodies = {name: describe() | {"after": f"{name}: it works"} for name in names}
    last, first, second = [
        propose(factory, name, body=bodies[name], part_of_id=parent)
        for name, parent in zip(names, [*parents, None], strict=True)
    ]

    printed = approve_row(factory, logins, first, second, last)

    assert printed == (
        "Approved 3 stories. They are built in this order:\n"
        "1. Home starts with what waits\n"
        "2. What changed\n"
        "3. What is coming next\n"
    )
    approved = factory.read(
        "select name, body from factory.entity_version version "
        "join factory.entity on entity.id = entity_id where kind = 'story'"
    )
    assert {story["name"]: story["body"] for story in approved} == bodies


def make_question(factory):
    add_story(factory, "Asking")
    bring_into_state(factory, "architecture_check", "waiting on you")
    return f"j{factory.list_jobs()[-1]['id']}"


def make_approved(factory):
    item = propose(factory, "Wrong one")
    ledger.decide(factory.owner, item, factory.person_id, True)
    return item


def make_declined(factory):
    item = propose(factory, "Wrong one")
    ledger.decide(factory.owner, item, factory.person_id, False, "No")
    return item


def make_goal(factory):
    return propose(factory, "Wrong one", "goal", {"text": "Why"})


def make_changed_story(factory):
    add_story(factory, "Wrong one")
    return propose(factory, "Wrong one")


def make_story_with_a_used_name(factory):
    item = propose(factory, "Wrong one")
    add_story(factory, "Wrong one")
    return item


WRONG_ITEMS = {
    "unknown": lambda _: "p999999",
    "no item": lambda _: "banana",
    "question": make_question,
    "approved": make_approved,
    "declined": make_declined,
    "goal": make_goal,
    "changed story": make_changed_story,
    "used name": make_story_with_a_used_name,
}


@pytest.mark.parametrize("kind", WRONG_ITEMS)
def test_one_wrong_item_refuses_the_whole_row(factory, logins, kind):
    """The stories before the wrong item are approved, or the item isn't named."""
    wrong = WRONG_ITEMS[kind](factory)
    good = [propose(factory, "First"), propose(factory, "Second")]

    refusal = assert_refused(factory, logins, *good, wrong)

    assert wrong in refusal or "Wrong one" in refusal
    # They still wait, so the same row works without the wrong item.
    approve_row(factory, logins, *good)


def test_an_item_can_be_in_a_row_only_once(factory, logins):
    """A story that is named twice gets two places in the row."""
    first, second = propose(factory, "First"), propose(factory, "Second")

    assert first in assert_refused(factory, logins, first, second, first)
    approve_row(factory, logins, first, second)


def test_a_row_has_at_least_two_stories(factory, logins):
    """A row of one story, or of none, is approved."""
    first, second = propose(factory, "First"), propose(factory, "Second")

    assert_refused(factory, logins)
    assert_refused(factory, logins, first)
    approve_row(factory, logins, first, second)


def test_a_second_row_waits_until_the_first_is_over(factory, logins):
    """A row opens beside another, or an ended story keeps its row open forever."""
    write_story_script(factory, architecture_check=[ASK])
    start_row(factory, logins, "First", "Second")
    later = [propose(factory, "Third"), propose(factory, "Fourth")]
    assert_refused(factory, logins, *later)

    run_to_the_end(factory, logins)
    end_question(factory, logins, "First")
    assert_refused(factory, logins, *later)
    run_to_the_end(factory, logins)
    pass_demo(factory, logins, "Second")
    # Every story is over, but the row still needs the final yes.
    assert_refused(factory, logins, *later)
    approve(factory, logins, find_item(factory))

    approve_row(factory, logins, *later)
    assert read_heading(factory, "Third").endswith("· queued, story 1 of 2 in a row")
