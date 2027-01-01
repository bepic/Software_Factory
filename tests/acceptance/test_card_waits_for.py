"""The card for the final yes names the unfinished stories that it waits for."""

from final_yes import (
    ASK,
    PASS,
    approve,
    describe_answers,
    describe_not_yet,
    describe_unfinished,
    end_question,
    find_item,
    find_main,
    find_only_card,
    list_lines_while_unfinished,
    read_card,
    read_card_of,
    tidy,
)
from interruptions import run_to_the_end
from shown_page import ShownPage
from story_rows import propose
from test_final_yes import finish_row
from test_not_yet import NOTE, approve_outside, say_not_yet
from test_step_line import load_source
from test_story_opens_from_the_map import (
    find_entry_id,
    list_links,
    read_id,
    record_mismatches,
    shows_only,
)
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


def test_each_unfinished_story_on_the_card_is_a_link(factory, logins):
    """A name opens nothing or another story, or more than the names is a link."""
    finish_row(factory, logins, "First", "Second", architecture_check=[PASS, ASK])
    end_question(factory, logins, "Second")
    states = {
        "Larger names": "waiting on you",
        "Darker lines": "blocked",
        "Fewer words": "running",
        "Shorter list": "queued",
        "Quicker start": "queued",
    }
    story_ids = {}
    for name, state in states.items():
        story_ids[name] = add_story(factory, name)
        bring_into_state(factory, "architecture_check", state)
    # These two don't match git. The first one has more than one entry because of that.
    record_mismatches(factory, story_ids["Larger names"], story_ids["Quicker start"])

    page = ShownPage(load_source(factory))
    assert read_card_of(page).endswith(describe_unfinished(*states))
    # The second story ended before its merge, so it has no link.
    entry_ids = {name: find_entry_id(page, name) for name in ("First", *states)}
    for name, entry_id in entry_ids.items():
        assert shows_only(page, entry_id), f"More than {name} is shown"
    links = [
        (link.read_text(), read_id(link)) for link in list_links(find_only_card(page))
    ]
    assert links == list(entry_ids.items())


def test_after_a_not_yet_the_card_ends_with_three_lines(factory, logins):
    """The card still offers a yes, mixes up its lines, or a name adds markup."""
    finish_row(factory, logins, "First", "Second")
    say_not_yet(factory, logins, find_item(factory), NOTE)
    # The marks would be missing if the page took them for its own.
    name = "Shorter <b>list</b> &amp; more"
    add_story(factory, name)

    page = ShownPage(load_source(factory))
    lines = list_lines_while_unfinished(NOTE, name)
    assert read_card_of(page).endswith(
        f"Version to try: {find_main(factory)} {' '.join(lines)}"
    )
    card = find_only_card(page)
    texts = [tidy(element.read_text()) for element in card.list_elements()]
    assert [text for text in texts if text in lines] == lines
    links = [link.read_text() for link in list_links(card)]
    assert links == ["First", "Second", name]


def test_the_card_offers_a_yes_again_when_the_fix_ends_without_a_merge(factory, logins):
    """The card keeps the short words after the fix ended, or its yes is refused."""
    finish_row(factory, logins, "First", "Second", architecture_check=[PASS, PASS, ASK])
    item = find_item(factory)
    say_not_yet(factory, logins, item, NOTE)
    answered = read_card(factory)
    assert answered.endswith(f"{describe_answers(item)} {describe_not_yet(NOTE)}")

    approve_outside(factory, logins)
    run_to_the_end(factory, logins)
    lines = list_lines_while_unfinished(NOTE, "Outside")
    assert read_card(factory).endswith(" ".join(lines))

    end_question(factory, logins, "Outside")
    assert read_card(factory) == answered
    approve(factory, logins, item)
