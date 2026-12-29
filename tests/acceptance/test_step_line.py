"""Each finished step of an opened story has one plain line below its name and state.

These tests record results as the runner did before this story, so the factory's own
sentences are shown. test_agent_sentence.py covers the sentences of agents.

No browser runs here and no script does. shown_page.py and styled_page.py work out
from the page's styles what is shown. The tests expect:

- The line is in the step's <summary>, so it is visible while the step is closed and
  tapping it opens the step.
- It is in an element of its own that starts a new line: a <div>, a <p>, or something
  with `display: block`, `flex` or `grid`.
- While no story is opened it is hidden with `display: none`.
"""

import re

import pytest
import styled_page
from shown_page import ShownPage
from styled_page import StyledPage
from test_open_step import claim, find_openers, list_child_elements
from test_story_opens_from_the_map import find_entry_id, find_part
from test_story_path import STEPS, add_story, move_to

from factory import ledger
from factory.ledger import NextJob, Result
from factory.status_page import write_status_page

NO_ROUNDS = "No fix rounds are left. Approve to try again."
# As src/factory/stages.py records it when a story is ready to try.
READY = {
    "reason": "Ready to demo. Approve to merge, or decline to send it back.",
    "evidence": {"before": "No", "after": "Yes", "pull_request": ""},
    "stage_if_approved": "merging",
    "stage_if_declined": "building",
}
CHECKS_PASSED = "All automatic checks passed."
TESTS_PASSED = "The new tests failed, as they should, because nothing was built yet."
BUILD_REFUSED = "The factory didn't accept the work, so it went back to the lead."
NONE_LEFT = (
    "The factory didn't accept the work, and no fix rounds were left, so it asked you."
)
OTHER_QUESTION = "Open this step to read the question."
WENT_WRONG = "Something went wrong. Open this step to read what."
READY_TO_TRY = "It was ready for you to try."


def go_to(stage, fix_round=0):
    return {"next_job": NextJob(stage, fix_round)}


def ask(stage, reason="Which one?", **others):
    return {"reason": reason, "stage_if_approved": stage} | others


PASSED = [
    (
        "architecture_check",
        go_to("test_writing"),
        "The architect found no conflict with what you decided.",
    ),
    ("test_writing", go_to("building"), TESTS_PASSED),
    ("building", go_to("reviewing"), CHECKS_PASSED),
    (
        "reviewing",
        go_to("demo"),
        "The reviewer found nothing that had to be fixed first.",
    ),
    ("demo", go_to("merging"), "There was nothing to try, so it went on by itself."),
    (
        "merging",
        go_to("architecture_record"),
        "The change is now part of your factory.",
    ),
    ("architecture_record", {}, "The architect wrote down what changed."),
]
SENT_BACK = [
    (
        "test_writing",
        go_to("test_writing", 1),
        "The factory didn't accept the tests, so they went back to the test writer.",
    ),
    ("building", go_to("building", 1), BUILD_REFUSED),
    (
        "reviewing",
        go_to("building", 1),
        "The reviewer found something to fix, so it went back to the lead.",
    ),
    (
        "demo",
        go_to("building", 1),
        "A check on GitHub failed, so it went back to the lead.",
    ),
    # No stage ends like this today, so there is no sentence of its own for it.
    ("merging", go_to("building", 1), "Open this step to read what happened."),
]
ASKED = [
    (
        "building",
        ask("reviewing", evidence={"asked_about_size": True}),
        "All automatic checks passed, but the change is large, so the factory "
        "asked you.",
    ),
    (
        "test_writing",
        ask("test_writing", f"The new tests don't prove it. {NO_ROUNDS}"),
        NONE_LEFT,
    ),
    (
        "building",
        ask("building", f"The build doesn't pass its checks. {NO_ROUNDS}"),
        NONE_LEFT,
    ),
    (
        "reviewing",
        ask("building", f"A name is unclear. {NO_ROUNDS}"),
        "The reviewer found something to fix, but no fix rounds were left, so the "
        "factory asked you.",
    ),
    (
        "demo",
        ask("building", f"The pull request's checks failed. {NO_ROUNDS}"),
        "A check on GitHub failed, and no fix rounds were left, so the factory "
        "asked you.",
    ),
    ("demo", READY, READY_TO_TRY),
    ("building", ask("building", f"{NO_ROUNDS} Or is this right?"), OTHER_QUESTION),
    *(
        (stage, ask(stage), OTHER_QUESTION)
        for stage in STEPS
        if stage not in ("demo", "merging")
    ),
]


def load_source(factory):
    write_status_page(factory.runner, factory.config.status_page)
    return factory.config.status_page.read_text()


def find_step(page, entry_id, stage):
    """Return the row of a step in an opened story."""
    [path] = [e for e in page.find(entry_id).list_elements() if e.is_path()]
    return list_child_elements(path)[list(STEPS).index(stage)]


def find_summary(page, entry_id, stage):
    """Return what is visible of a step while it is closed."""
    openers = find_openers(find_step(page, entry_id, stage))
    assert len(openers) == 1, f"The step {STEPS[stage]} can't be opened"
    summary = list_child_elements(openers[0])[0]
    assert summary.tag == "summary"
    return summary


def read_line(factory, stage, name="Add numbers"):
    """Return what a closed step shows below its name and state.

    Home shows only the name and state, and nothing at all of a finished story.
    """
    page = ShownPage(load_source(factory))
    entry_id = find_entry_id(page, name)
    summary = find_summary(page, entry_id, stage)
    at_home = page.read_shown(within=summary)
    opened = page.read_shown(entry_id, within=summary)
    if find_part(page, page.find(entry_id)) == "Done":
        assert not at_home, f"Home shows a step of a finished story: {at_home}"
        found = re.match(rf"{STEPS[stage]}: (done|stopped|not reached)\b", opened)
        assert found, opened
        return opened.removeprefix(found[0]).strip()
    assert re.fullmatch(rf"{STEPS[stage]}: [a-z0-9, ]+", at_home), at_home
    assert opened.startswith(at_home), opened
    return opened.removeprefix(at_home).strip()


def record(factory, result, reason="Because", **what_follows):
    """End the next queued job as the runner did before this story."""
    outcome = Result(result, reason, **what_follows)
    ledger.record_result(factory.runner, claim(factory), outcome, run_id=None)


def record_at(factory, stage, result, what_follows):
    add_story(factory)
    move_to(factory, stage)
    record(factory, result, **what_follows)


@pytest.mark.parametrize(("stage", "what_follows", "sentence"), PASSED)
def test_a_passed_step_says_what_that_means(factory, stage, what_follows, sentence):
    """A passed step has no line, another step's sentence, or a needless number."""
    record_at(factory, stage, "passed", what_follows)

    assert read_line(factory, stage) == f"Factory: {sentence}"


@pytest.mark.parametrize(("stage", "what_follows", "sentence"), SENT_BACK)
def test_a_step_that_was_sent_back_says_so(factory, stage, what_follows, sentence):
    """A step that was sent back looks as if it passed, or names the wrong reason."""
    record_at(factory, stage, "failed", what_follows)

    expected = f"Sent back on attempt 1. Factory: {sentence}"
    assert read_line(factory, stage) == expected


@pytest.mark.parametrize(("stage", "what_follows", "sentence"), ASKED)
def test_a_step_that_asked_says_what_it_asked_about(
    factory, stage, what_follows, sentence
):
    """An older question about size, fix rounds or the demo is taken for another."""
    record_at(factory, stage, "waiting_on_owner", what_follows)

    expected = f"Asked you on attempt 1. Factory: {sentence}"
    assert read_line(factory, stage) == expected


@pytest.mark.parametrize("stage", STEPS)
def test_a_step_that_could_not_continue_says_so(factory, stage):
    """A step where something broke shows a sentence about passing or asking."""
    record_at(factory, stage, "blocked", ask(stage, "The disk is full"))

    expected = f"Could not continue on attempt 1. Factory: {WENT_WRONG}"
    assert read_line(factory, stage) == expected


@pytest.mark.parametrize(
    ("approved", "answer"), [(True, "You approved."), (False, "You declined.")]
)
@pytest.mark.parametrize(
    ("result", "what_follows", "start", "sentence"),
    [
        ("waiting_on_owner", READY, "Asked you", READY_TO_TRY),
        ("blocked", ask("demo"), "Could not continue", WENT_WRONG),
    ],
)
def test_the_owners_answer_is_in_the_line(
    factory, result, what_follows, start, sentence, approved, answer
):
    """A question that was answered looks as if it is still open."""
    record_at(factory, "demo", result, what_follows)
    factory.answer(approved)

    expected = f"{start} on attempt 1. {answer} Factory: {sentence}"
    assert read_line(factory, "demo") == expected


def test_the_line_is_about_the_newest_finished_attempt(factory):
    """The line stays on the first attempt, or counts one that is still running."""
    add_story(factory)
    move_to(factory, "building")
    record(factory, "failed", **go_to("building", 1))
    claim(factory)
    refused = f"Sent back on attempt 1. Factory: {BUILD_REFUSED}"
    assert read_line(factory, "building") == refused

    ledger.requeue_interrupted_jobs(factory.runner, "test runner")
    record(factory, "passed", **go_to("reviewing", 1))
    passed = f"Passed on attempt 2. Factory: {CHECKS_PASSED}"
    assert read_line(factory, "building") == passed


def test_a_step_that_is_not_done_anymore_says_which_attempt_passed(factory):
    """A build that has to be done again looks as if it is finished."""
    add_story(factory)
    move_to(factory, "building")
    record(factory, "passed", **go_to("reviewing"))
    assert read_line(factory, "building") == f"Factory: {CHECKS_PASSED}"

    record(factory, "failed", **go_to("building", 1))
    expected = f"Passed on attempt 1. Factory: {CHECKS_PASSED}"
    assert read_line(factory, "building") == expected


def test_only_steps_with_a_finished_attempt_have_a_line(factory):
    """A step that is running or still to come already says how it went."""
    add_story(factory)
    move_to(factory, "building")
    claim(factory)

    assert read_line(factory, "test_writing") == f"Factory: {TESTS_PASSED}"
    page = ShownPage(load_source(factory))
    entry_id = find_entry_id(page, "Add numbers")
    states = ["current, running", *["still to come"] * 4]
    for stage, state in zip(list(STEPS)[2:], states, strict=True):
        step = find_step(page, entry_id, stage)
        assert page.read_shown(entry_id, step) == f"{STEPS[stage]}: {state}"


def is_bold(page, element):
    for holder in page.list_with_ancestors(element):
        weight = page.read(holder, "font-weight")
        if weight not in (None, "inherit", "unset"):
            return weight not in ("normal", "400")
        if re.fullmatch(r"b|strong|th|h[1-6]", holder.tag):
            return True
    return False


def starts_a_new_line(page, element):
    display = page.read(element, "display")
    if display is None:
        return element.tag in ("div", "p")
    return display in ("block", "flex", "grid")


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize(
    ("stage", "line"),
    [
        ("test_writing", f"Factory: {TESTS_PASSED}"),
        ("building", f"Asked you on attempt 1. Factory: {OTHER_QUESTION}"),
    ],
    ids=["done", "current"],
)
def test_the_line_is_easy_to_read(factory, monkeypatch, stage, line, is_dark):
    """The line is small, grey, bold on the current step, or beside the state."""
    # styled_page.py reads only the properties in this set.
    known = styled_page.PROPERTIES | {"font-weight"}
    monkeypatch.setattr(styled_page, "PROPERTIES", known)
    record_at(factory, "building", "waiting_on_owner", ask("building"))
    source = load_source(factory)
    entry_id = find_entry_id(ShownPage(source), "Add numbers")
    page = StyledPage(source, entry_id, is_dark=is_dark)

    summary = find_summary(page, entry_id, stage)
    [holders] = page.find_holders(re.escape(line), within=summary)
    [body] = [element for element in page.elements if element.tag == "body"]
    for holder in holders:
        assert page.read_font_size(holder) >= 16
        assert page.read_text_color(holder) == page.read_text_color(body)
        assert not is_bold(page, holder), "The line is bold"
        around = page.list_with_ancestors(holder)
        inside = around[: around.index(summary)]
        assert any(
            starts_a_new_line(page, element) and STEPS[stage] not in element.read_text()
            for element in inside
        ), "The line is not on a line of its own"
