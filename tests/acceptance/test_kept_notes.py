"""What an agent lists when it passes a step is kept, for the owner to read.

Real stories run here with stand-in agents, whose answers have the fields that
src/factory/agents/events.py names. The page is read as saved, and no script runs.
The tests expect:

- Each note is the whole text of an element of its own: an <li>, a <p> or a <div>.
- The number of notes is in the step's <summary>, in an element of its own that starts
  a new line, as test_step_line.py describes for the step's sentence.
"""

import json
import re
from pathlib import Path

import pytest
from project import WRITE_CODE, WRITE_TEST
from shown_page import ShownPage
from styled_page import StyledPage
from test_agent_explanation import BUILD_RESULT, write_calculator
from test_agent_sentence import tell, write_take
from test_change_request import go_on, request_change
from test_examples import GOOD_TEST, check, epic, read_example  # noqa: F401
from test_open_step import (
    do_next,
    find_rows,
    read_attempts,
    read_only_attempt,
)
from test_step_line import (
    CHECKS_PASSED,
    WENT_WRONG,
    find_step,
    find_summary,
    load_source,
    read_line,
    starts_a_new_line,
)
from test_story_opens_from_the_map import find_entry_id
from test_story_path import STEPS, add_story

from factory.ledger import NextJob

ROW_TAGS = ("li", "p", "div")
COUNT = r"\d+ notes? inside"
TIME = r"· \d+ s"
NO_COST = "No cost recorded"
NO_CONFLICT = "Factory: The architect found no conflict with what you decided."
WRONG_CODE = "def add(first, second):\n    return 0\n"
AUTHORS = {
    "architecture_check": "architect",
    "test_writing": "test writer",
    "building": "lead",
    "reviewing": "reviewer",
    "architecture_record": "architect",
}
NOTES = {
    "architecture_check": [
        "Zero is a sum too.",
        '</li></details><script>alert("x")</script> <b>Sums</b> & "more" &lt;',
        "It goes on and on. " * 200 + "This is the end.",
        "A name could be shorter.",
    ],
    "test_writing": ["I left out cents."],
    "building": ["The name is long.", "Another sum may come."],
    "reviewing": ["Look at cents one day."],
    "architecture_record": ["A decision may be old.", "A goal may be too."],
}


def passing(action, *notes, reason="Because"):
    """Do the work, and pass it with these notes."""
    return action | tell("passed", reason, notes)


def label(stage):
    return f"What the {AUTHORS[stage]} also noted, for you to read:"


def show_notes(stage, *notes):
    """Return the text that the page shows for the notes of one attempt."""
    return " ".join(" ".join([label(stage), *notes]).split())


def limit_size(factory):
    object.__setattr__(factory.config, "max_changed_lines", 5)


def read_verdicts(factory):
    return factory.read("select * from factory.verdict order by id")


def list_rows(factory, stage, texts):
    """List the rows of a step that show exactly one of these texts."""
    wanted = [" ".join(text.split()) for text in texts]
    rows = [
        element
        for element in find_rows(factory)[STEPS[stage]].list_elements()
        if element.tag in ROW_TAGS and element.read_text() in wanted
    ]
    # An element around a single row has the same text, and is no row itself.
    return [
        row.read_text()
        for row in rows
        if not any(other in rows for other in row.list_elements()[1:])
    ]


def test_every_agent_that_passed_keeps_its_list(story):
    """A list is lost, cut off, out of order, read as markup, or stops the story."""
    actions = {"test_writing": WRITE_TEST, "building": WRITE_CODE}
    script = {
        stage: [passing(actions.get(stage, {}), *notes)]
        for stage, notes in NOTES.items()
    }
    story.run(**script)

    assert story.list_stages() == [(stage, 0, "passed") for stage in STEPS]
    for stage, notes in NOTES.items():
        assert show_notes(stage, *notes) in read_only_attempt(story, stage)
        expected = [" ".join(note.split()) for note in notes]
        assert list_rows(story, stage, notes) == expected
        noun = "note" if len(notes) == 1 else "notes"
        assert read_line(story, stage).endswith(f" {len(notes)} {noun} inside")


def test_each_attempt_shows_its_own_notes_in_their_place(story):
    """A question about size loses the list, or notes stand at the wrong attempt."""
    limit_size(story)
    story.run(
        building=[
            passing(write_take(1), "First note", reason="Why one"),
            passing(write_take(2), "Second note", "Third note", reason="Why two"),
        ],
        reviewing=[tell("failed", "Unclear", ["Say what it does"])],
    )
    story.answer(approved=True, reason="Go ahead")
    go_on(story)

    first, second = read_attempts(story, "building")
    size = (
        r"The change is \d+ lines\. Approve to keep it as one story, "
        r"or decline to end the story here and split it\."
    )
    explained = "The lead's explanation: Why"
    first_notes = re.escape(show_notes("building", "First note"))
    assert re.fullmatch(
        rf": Asked you {TIME} {size} {explained} one {first_notes} "
        rf"You approved: Go ahead {NO_COST}",
        first.strip(),
    ), first
    second_notes = re.escape(show_notes("building", "Second note", "Third note"))
    assert re.fullmatch(
        rf": Passed · fix round 1 {TIME} {BUILD_RESULT} {explained} two "
        rf"{second_notes} {NO_COST}",
        second.strip(),
    ), second
    expected = f"Passed on attempt 2. Factory: {CHECKS_PASSED} 3 notes inside"
    assert read_line(story, "building") == expected


def test_home_shows_notes_only_in_the_step(story):
    """Home counts notes, or repeats them as a question or as something that changed."""
    limit_size(story)
    story.run(building=[passing(WRITE_CODE, "Cents are cut off")])

    page = ShownPage(load_source(story))
    entry_id = find_entry_id(page, "Add numbers")
    step = find_step(page, entry_id, "building")
    notes = show_notes("building", "Cents are cut off")
    home = page.read_shown()
    assert notes in page.read_shown(within=step)
    assert home.count("Cents are cut off") == 1
    assert not re.search(COUNT, home)
    sentence = "Nothing is running. 1 question waits for you."
    assert f"{sentence} What we are building and why" in home

    opened = page.read_shown(entry_id)
    assert opened.count("Cents are cut off") == 1
    assert re.findall(COUNT, opened) == ["1 note inside"]


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
def test_the_count_is_a_small_grey_line(story, is_dark):
    """The count looks like the step's sentence, or stands behind it."""
    limit_size(story)
    story.run(
        test_writing=[passing(WRITE_TEST, "One")],
        building=[passing(WRITE_CODE, "Two", "Three")],
    )
    source = load_source(story)
    entry_id = find_entry_id(ShownPage(source), "Add numbers")
    page = StyledPage(source, entry_id, is_dark=is_dark)
    done = find_summary(page, entry_id, "test_writing")
    # The state of a step already has the page's grey.
    [[state]] = page.find_holders(r"\bdone\b", within=done)

    counts = {"test_writing": "1 note inside", "building": "2 notes inside"}
    for stage, count in counts.items():
        summary = find_summary(page, entry_id, stage)
        assert page.read_shown(entry_id, within=summary).endswith(f" {count}")
        [holders] = page.find_holders(count, within=summary)
        for holder in holders:
            assert page.read_font_size(holder) == 14
            assert page.read_text_color(holder) == page.read_text_color(state)
            around = page.list_with_ancestors(holder)
            assert any(
                starts_a_new_line(page, element) and element.read_text() == count
                for element in around[: around.index(summary)]
            ), "The count is not on a line of its own"


def test_empty_notes_are_left_out(story):
    """An empty note is counted or has a row, or a label stands above nothing."""
    story.run(
        architecture_check=[passing({}, "", "Zero is a sum too.", "  ", "\n\t")],
        reviewing=[passing({}, "", " \n ")],
    )

    kept = read_only_attempt(story, "architecture_check")
    assert show_notes("architecture_check", "Zero is a sum too.") in kept
    assert read_line(story, "architecture_check") == f"{NO_CONFLICT} 1 note inside"
    assert list_rows(story, "architecture_check", [""]) == []
    assert "also noted" not in read_only_attempt(story, "reviewing")
    assert not re.search(COUNT, read_line(story, "reviewing"))


def test_the_list_of_refused_work_is_not_kept(story):
    """Notes about refused work are kept, or hide the factory's own problems."""
    passes_already = "def test_new():\n    assert True\n"
    bad_test = {"write": {"tests/acceptance/test_new.py": passes_already}}
    # The second attempt finds the refused file in its folder again.
    good_test = WRITE_TEST | {"shell": "rm -f tests/acceptance/test_new.py"}
    story.run(
        test_writing=[passing(bad_test, "Refused"), passing(good_test, "Kept")],
        building=[
            passing(write_calculator(WRONG_CODE), "Refused"),
            passing(WRITE_CODE, "Kept"),
        ],
        # A reviewer may not change anything.
        reviewing=[passing(write_calculator("sneaky = 1\n"), "Refused")],
    )

    sent_back = [row for row in read_verdicts(story) if row["result"] == "failed"]
    stages = ("test_writing", "building")
    for stage, verdict in zip(stages, sent_back, strict=True):
        refused, accepted = read_attempts(story, stage)
        problems = verdict["evidence"]["problems"]
        assert problems
        words = " ".join(" ".join([verdict["reason"], *problems]).split())
        expected = rf": Sent back {TIME} {re.escape(words)} {NO_COST}"
        assert re.fullmatch(expected, refused.strip()), refused
        assert show_notes(stage, "Kept") in accepted
        assert read_line(story, stage).endswith(" 1 note inside")
    expected = f"Could not continue on attempt 1. Factory: {WENT_WRONG}"
    assert read_line(story, "reviewing") == expected
    assert "Refused" not in str(read_verdicts(story))


def test_no_later_agent_gets_a_note(factory):
    """A note reaches a later agent, or a list that it needs doesn't anymore."""
    add_story(factory)
    limit_size(factory)
    factory.run(
        architecture_check=[
            tell("ask_owner", "Which sums?", ["Are cents sums?"]),
            passing({}, "Note 1"),
        ],
        test_writing=[passing(WRITE_TEST, "Note 2")],
        building=[
            passing(write_take(1), "Note 3"),
            passing(write_calculator(WRONG_CODE)),
            passing(write_take(2), "Note 4"),
            passing(write_take(3), "Note 5"),
            passing(write_take(4), "Note 6"),
        ],
        reviewing=[
            tell("failed", "Unclear", ["Say what it does"]),
            passing({}, "Note 7"),
            passing({}, "Note 8"),
        ],
        architecture_record=[passing({}, "Note 9")],
    )
    factory.answer(approved=True)
    go_on(factory)
    request_change(factory, "Shorter")
    go_on(factory)
    assert factory.list_stages()[-1] == ("demo", 2, "waiting_on_owner")
    factory.answer(approved=False, reason="Wrong color")
    go_on(factory)
    factory.answer(approved=True)
    go_on(factory)

    assert factory.list_stages()[-1] == ("architecture_record", 0, "passed")
    assert read_line(factory, "building").endswith(" 4 notes inside")
    assert read_line(factory, "reviewing").endswith(" 2 notes inside")
    received = (factory.folder / "tasks.jsonl").read_text()
    assert not re.findall(r"Note \d", received)

    [refused] = [
        row
        for row in read_verdicts(factory)
        if row["reason"] == "The build doesn't pass its checks"
    ]
    needed = [
        ("architecture_check", 1, ["Are cents sums?"]),
        ("building", 2, refused["evidence"]["problems"]),
        ("building", 3, ["Say what it does"]),
    ]
    for stage, turn, problems in needed:
        task = json.dumps(factory.list_tasks(stage)[turn])
        assert problems
        for problem in problems:
            assert json.dumps(problem) in task


def test_a_character_that_cannot_be_stored_is_replaced(story):
    """An odd character costs the note, the whole list, or a new try."""
    odd = ["Null\0sign, café 😀", "Half\ud800sign", "Plain"]
    story.run(
        architecture_check=[passing({}, *odd)],
        building=[passing(WRITE_CODE, *odd)],
    )

    succeeded = ["succeeded"] * 5
    assert [run["outcome"] for run in story.list_runs()] == succeeded
    for stage in ("architecture_check", "building"):
        attempt = read_only_attempt(story, stage)
        before, _, notes = attempt.partition(label(stage))
        assert notes, f"No notes in: {before}"
        # Which character replaces it is free, so it is only read as some text.
        assert re.fullmatch(
            rf" Null[^\0]{{1,8}}sign, café 😀 Half.{{1,8}}sign Plain {NO_COST}",
            notes.rstrip(),
        ), notes
        assert read_line(story, stage).endswith(" 3 notes inside")


@pytest.mark.parametrize(
    "problems",
    ["Just text", None, [5], ["Text", None], {"Text": "Text"}],
    ids=["text", "nothing", "number", "mixed", "object"],
)
def test_a_list_in_the_wrong_form_is_still_refused(story, problems):
    """A list that isn't one is mended or dropped, instead of asked for again."""
    odd = tell("passed")
    odd["say"][0]["answer"]["problems"] = problems
    story.run(architecture_check=[odd, passing({}, "Right form")])

    outcomes = [run["outcome"] for run in story.list_runs()]
    assert outcomes[:2] == ["failed", "succeeded"]
    assert read_line(story, "architecture_check") == f"{NO_CONFLICT} 1 note inside"


def test_attempts_from_before_look_as_they_did(factory):
    """An older pass that recorded problems gets a label or a count."""
    add_story(factory, "Old story")
    to_tests = {"next_job": NextJob("test_writing", 0)}
    do_next(factory, "passed", "Fits", ["Listed then"], **to_tests)
    do_next(factory, "waiting_on_owner", stage_if_approved="test_writing")
    add_story(factory, "New story")
    factory.run(architecture_check=[passing({}, "Listed now")])

    stage = "architecture_check"
    [new] = read_attempts(factory, stage, "New story")
    assert show_notes(stage, "Listed now") in new
    assert read_line(factory, stage, "New story") == f"{NO_CONFLICT} 1 note inside"
    [old] = read_attempts(factory, stage, "Old story")
    expected = rf": Passed {TIME} Fits Listed then {NO_COST}"
    assert re.fullmatch(expected, old.strip()), old
    assert read_line(factory, stage, "Old story") == NO_CONFLICT


def test_notes_about_a_hidden_test_are_not_kept(epic):  # noqa: F811
    """The list of the agent that writes hidden tests gives an example away."""
    add_story(epic)
    epic.run(architecture_check=[passing({}, "Listed openly")])
    path = f"tests/examples/test_example_{epic.example_id}.py"
    shown = check(epic, passing({"write": {path: GOOD_TEST}}, "Two and two make four"))

    assert "ready for you to confirm" in shown[0]
    assert read_example(epic)["test"] == GOOD_TEST
    page = load_source(epic)
    assert "Listed openly" in page
    kept = [*shown, page]
    for table in ("example_outcome", "run", "verdict", "job", "note", "tool_call"):
        kept.append(str(epic.read(f"select * from factory.{table}")))
    assert "make four" not in " ".join(kept)


def test_the_design_document_explains_the_notes():
    """The document doesn't say who reads the notes, so a later change shares them.

    It looks for one paragraph or table row that has a word starting with "note",
    the words "later agent" or "later agents", and "me", "my" or "I" for the owner.
    """
    document = Path(__file__).parents[2] / "docs" / "v1.md"
    parts = re.split(r"\n\n|\n(?=\|)", document.read_text())
    texts = [" ".join(part.split()) for part in parts]
    wanted = (r"\b[Nn]ote", r"\b[Ll]ater agents?\b", r"\b(me|my|I)\b")
    assert [
        text for text in texts if all(re.search(words, text) for words in wanted)
    ], "docs/v1.md doesn't say that notes are for the owner and not for later agents"
