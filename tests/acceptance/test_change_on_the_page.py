"""The page offers a change at the question about size, and shows what came of it.

test_change_request.py covers the command and what the agents get. test_step_line.py
explains where the line of a step is.
"""

from project import say
from shown_page import ShownPage
from test_agent_explanation import write_calculator
from test_agent_sentence import tell, write_take
from test_change_request import (
    HANDOVER,
    OPENING,
    add_question,
    add_size_question,
    go_on,
    request_change,
    run_to_size_question,
)
from test_open_step import find_openers, read_attempts
from test_step_line import NO_ROUNDS, READY, ask, find_step, load_source, read_line
from test_story_opens_from_the_map import find_entry_id

ABOUT_CHANGE = (
    "Keeps it as one story. The lead makes your change before the review. "
    "A note with an approval is only a remark."
)
FIRST = "You can now add two numbers."
SECOND = "Adding two numbers now has the name you asked for."


def test_only_the_question_about_size_offers_a_change(factory):
    """The command is not offered, or also where it would be refused."""
    add_question(factory, "Demo", "demo", **READY)
    add_question(factory, "Unclear", "building", **ask("building"))
    out_of_rounds = ask("building", f"The build doesn't pass. {NO_ROUNDS}")
    add_question(factory, "Out of rounds", "building", **out_of_rounds)
    add_question(factory, "Stuck", "building", "blocked", **ask("building"))
    item = f"j{add_size_question(factory)}"

    source = load_source(factory)
    page = ShownPage(source)
    entry = page.find(find_entry_id(page, "Large"))
    command = f'factory change {item} "what to change"'
    assert (
        f'factory approve {item} factory decline {item} "reason" '
        f"Declining ends the story. {command} {ABOUT_CHANGE}"
    ) in page.read_shown(within=entry)
    codes = [e.read_text() for e in entry.list_elements() if e.tag == "code"]
    assert command in codes, "The command can't be copied as the other two can"
    assert source.count("factory change") == 1


def test_the_line_at_build_says_that_you_asked_for_a_change(story):
    """The line says that you approved, or counts the attempts wrong."""
    wrong = write_calculator("def add(first, second):\n    return 7\n")
    first = write_take(1) | tell("passed", in_short=FIRST)
    second = write_take(2) | tell("passed", in_short=SECOND)
    run_to_size_question(story, building=[wrong, first, second])
    request_change(story)

    asked = f"Asked you on attempt 2. You asked for a change. Lead: {FIRST}"
    assert read_line(story, "building") == asked
    go_on(story)
    assert read_line(story, "building") == f"Passed on attempt 3. Lead: {SECOND}"


def test_the_opened_build_shows_your_words(story):
    """Your words are cut, stand behind the stored opening, or add markup."""
    note = "Say <b>sum</b> & <img src=x onerror=alert(1)>"
    run_to_size_question(story)
    request_change(story, note)
    go_on(story)

    attempts = read_attempts(story, "building")
    assert len(attempts) == 2, "The lead didn't build again"
    asked, made = attempts
    assert f"You asked for a change: {note}" in asked
    assert OPENING not in asked
    assert "You asked for a change" not in made
    assert "<img" not in load_source(story)


def test_the_handover_is_not_an_attempt_at_the_review(story):
    """The review looks as if it sent the story back before it ran."""
    sentence = "Sums do what you asked for."
    run_to_size_question(
        story,
        building=[write_take(1), say("ask_owner", "Which name?"), write_take(2)],
        reviewing=[tell("passed", in_short=sentence)],
    )
    request_change(story)
    go_on(story)
    page = ShownPage(load_source(story))
    step = find_step(page, find_entry_id(page, "Add numbers"), "reviewing")
    assert step.read_text() == "Review: still to come"
    assert find_openers(step) == []

    story.answer(approved=True)
    go_on(story)
    assert read_line(story, "reviewing") == f"Reviewer: {sentence}"
    [attempt] = read_attempts(story, "reviewing")
    assert HANDOVER not in attempt
