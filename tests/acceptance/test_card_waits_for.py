"""The card for the final yes names the unfinished stories that it waits for."""

from final_yes import (
    approve,
    describe_not_yet,
    describe_unfinished,
    find_item,
    find_main,
    find_only_card,
    read_card,
    read_card_of,
)
from shown_page import ShownPage
from story_rows import propose
from test_final_yes import finish_row
from test_not_yet import NOTE, say_not_yet
from test_step_line import load_source
from test_story_opens_from_the_map import list_links
from test_story_path import add_story, bring_into_state, finish_job

from factory.ledger import NextJob


def test_the_card_names_every_unfinished_story_in_the_order_of_approval(
    factory, logins
):
    """A stopped story or a name is left out, a goal is named, or the order is wrong."""
    finish_row(factory, logins, "First", "Second")
    card = read_card(factory)
    goal = propose(factory, "Quick sums", kind="goal", body={"text": "Fast"})
    approve(factory, logins, goal)
    assert read_card(factory) == card, "A goal is never finished, so it can't count"

    # Neither the alphabet nor the order of the proposals is the order of approval.
    names = ["Queued", "Waiting", "Blocked", "Running"]
    items = {name: propose(factory, name) for name in reversed(names)}
    for name in names:
        approve(factory, logins, items[name])
    # The story that was approved first now has the newest step.
    finish_job(factory, "passed", next_job=NextJob("test_writing", 0))
    for state in ("waiting on you", "blocked", "running"):
        bring_into_state(factory, "architecture_check", state)
    states = factory.read("select state from factory.story_state order by story_id")
    assert [story["state"] for story in states[-4:]] == [
        "queued",
        "waiting_on_owner",
        "blocked",
        "claimed",
    ]

    line = describe_unfinished(*names)
    assert read_card(factory).endswith(f"Version to try: {find_main(factory)} {line}")


def test_the_names_are_plain_text_right_after_the_version(factory, logins):
    """A name adds markup or a link, or the line comes after the note of a "not yet"."""
    finish_row(factory, logins, "First", "Second")
    say_not_yet(factory, logins, find_item(factory), NOTE)
    # The marks would be missing if the page took them for its own.
    name = "Shorter <b>list</b> &amp; more"
    add_story(factory, name)

    page = ShownPage(load_source(factory))
    line = describe_unfinished(name)
    assert read_card_of(page).endswith(
        f"Version to try: {find_main(factory)} {line} {describe_not_yet(NOTE)}"
    )
    card = find_only_card(page)
    assert line in [element.read_text() for element in card.list_elements()]
    assert [link.read_text() for link in list_links(card)] == ["First", "Second"]
