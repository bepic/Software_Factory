"""The status page opens with the goals, their efforts and every story under them.

These tests read the part as text, so a state shown only by color counts as missing.
They expect:

- The part starts at an <h2> with its title and ends at the next <h2>, like the
  other parts of the page.
- The bold line of a story is the whole text of a <b> or <strong>.
- A step number reads "3 of 7", "3 out of 7" or "3/7".
- A count is a number right before its words: "2 merged", "0 merged", "3 under way",
  "1 ended without merging".
- The last group says "without" or "no", and then "goal" or "effort".
"""

import re
from dataclasses import dataclass

import pytest
from test_story_explains_itself import NEW_BODY, OLD_BODY
from test_story_path import (
    STEPS,
    Element,
    bring_into_state,
    finish_job,
    move_to,
    read_page,
    read_state,
)

from factory import ledger
from factory.ledger import Draft

TITLE = "What we are building and why"
STEP_NUMBER = re.compile(r"\b(\d+)\s*(?:/|of|out of)\s*7\b")
DONE_STORIES_SHOWN = 15


@dataclass(frozen=True)
class Part:
    text: str
    bold: list[str]
    tags: set[str]


def list_nodes(element):
    """List every text and element inside this one, in the order of the page."""
    for child in element.children:
        yield child
        if isinstance(child, Element):
            yield from list_nodes(child)


def list_titles(page):
    return [
        element.read_text() for element in page.list_elements() if element.tag == "h2"
    ]


def read_part(factory, title=TITLE):
    page = read_page(factory)
    assert list_titles(page).count(title) == 1, f'The page has no one part "{title}"'
    inside = False
    texts, elements = [], []
    for node in list_nodes(page):
        if isinstance(node, Element) and node.tag == "h2":
            inside = node.read_text() == title
        elif inside:
            (elements if isinstance(node, Element) else texts).append(node)
    return Part(
        text=" ".join(" ".join(texts).split()),
        bold=[node.read_text() for node in elements if node.tag in ("b", "strong")],
        tags={node.tag for node in elements},
    )


def assert_once_in_order(text, expected):
    for item in expected:
        assert text.count(item) == 1, f"{item!r} is not there exactly once in: {text}"
    assert sorted(expected, key=text.index) == expected, f"Wrong order in: {text}"


def read_between(text, start, end=None):
    """Return what stands between two texts, or after the first one."""
    assert start in text, f"{start!r} is missing in: {text}"
    rest = text.split(start, 1)[1]
    if end is None:
        return rest
    assert end in rest, f"{end!r} does not follow {start!r} in: {text}"
    return rest.split(end, 1)[0]


def describe(name):
    """The text of a goal or an effort in these tests."""
    return f"Why {name.lower()} matters."


def promise(name):
    """The outcome of a story in these tests."""
    return f"You get {name.lower()}."


def propose(factory, kind, name, part_of=None, body=None):
    if body is None and kind == "story":
        body = NEW_BODY | {"outcome": promise(name)}
    draft = Draft(
        kind, name, body or {"text": describe(name)}, "Needed", part_of_id=part_of
    )
    return ledger.propose_as_person(factory.owner, factory.person_id, draft)


def approve(factory, proposal_id):
    ledger.approve_proposal(factory.owner, proposal_id, factory.person_id)


def add(factory, kind, name, part_of=None, body=None):
    """Approve something new, or a change to it if the name exists."""
    approve(factory, propose(factory, kind, name, part_of, body))
    return ledger.find_entity(factory.owner, kind, name)


def add_in_order(factory, kind, names, part_of=None):
    """Approve in the order of the names what was proposed in the opposite order."""
    proposals = {name: propose(factory, kind, name, part_of) for name in names[::-1]}
    for name in names:
        approve(factory, proposals[name])
    return [ledger.find_entity(factory.owner, kind, name) for name in names]


def merge_story(factory):
    """Take the oldest queued story through all its steps."""
    move_to(factory, "architecture_record")
    finish_job(factory, "passed")


def end_story(factory):
    """End the oldest queued story before it merges."""
    finish_job(factory, "failed")


@pytest.fixture
def effort_id(factory):
    """An approved effort under a goal, with one ended story named Opener."""
    goal_id = add(factory, "goal", "Harbor")
    effort_id = add(factory, "epic", "Lantern", goal_id)
    add(factory, "story", "Opener", effort_id)
    end_story(factory)
    return effort_id


def read_story_state(factory, name):
    """Return what the story after Opener shows before its bold line.

    Opener keeps the counts of the effort out of the text.
    """
    return read_between(read_part(factory).text, "Opener", promise(name))


def test_the_part_comes_first_and_is_open(factory, effort_id):
    """The part is in the wrong place, must be opened, or pushes out another part."""
    add(factory, "story", "Kettle", effort_id)

    part = read_part(factory)
    page = read_page(factory)
    assert list_titles(page) == [
        TITLE,
        "Waiting on you",
        "Blocked",
        "Running",
        "Changed so far",
        "Done",
    ]
    above = page.read_text().split(TITLE)[0]
    assert re.search(r"0 waiting on you 0 blocked 0 running 1 queued", above)
    assert "Kettle" in part.text
    assert not part.tags & {"details", "dialog", "template"}


def test_goals_efforts_and_stories_are_nested_in_order_of_approval(factory):
    """Something is under the wrong parent, shown twice, or sorted another way."""
    workstream_id = ledger.register_entity(factory.owner, "workstream", "Factory")
    first_goal, second_goal = add_in_order(
        factory, "goal", ["Meadow", "Harbor"], workstream_id
    )
    # The efforts and stories of both goals are approved in turns.
    [copper] = add_in_order(factory, "epic", ["Copper"], second_goal)
    walnut, lantern = add_in_order(factory, "epic", ["Walnut", "Lantern"], first_goal)
    add_in_order(factory, "story", ["Violin"], lantern)
    add_in_order(factory, "story", ["Teapot", "Kettle", "Saddle"], copper)
    add_in_order(factory, "story", ["Ribbon", "Anchor"], walnut)
    # A later story that is finished must not move.
    end_story(factory)

    expected = []
    for name in ("Meadow", "Walnut"):
        expected += [name, describe(name)]
    for name in ("Ribbon", "Anchor"):
        expected += [promise(name), name]
    expected += ["Lantern", describe("Lantern"), promise("Violin"), "Violin"]
    for name in ("Harbor", "Copper"):
        expected += [name, describe(name)]
    for name in ("Teapot", "Kettle", "Saddle"):
        expected += [promise(name), name]
    assert_once_in_order(read_part(factory).text, expected)


def test_a_change_shows_the_newest_text_and_parent_in_the_old_place(factory):
    """An old text or parent is shown, or a change moves something to the end."""
    harbor = add(factory, "goal", "Harbor", body={"text": "Old harbor text"})
    meadow = add(factory, "goal", "Meadow", body={"text": "Meadow text"})
    lantern = add(factory, "epic", "Lantern", harbor, {"text": "Lantern text"})
    add(factory, "epic", "Walnut", harbor, {"text": "Old walnut text"})
    copper = add(factory, "epic", "Copper", meadow, {"text": "Copper text"})
    add(factory, "story", "Kettle", lantern, NEW_BODY | {"outcome": "Old outcome"})
    add(factory, "story", "Violin", copper)

    add(factory, "goal", "Harbor", body={"text": "New harbor text"})
    add(factory, "epic", "Walnut", meadow, {"text": "New walnut text"})
    add(factory, "story", "Kettle", copper, NEW_BODY | {"outcome": "New outcome"})
    # A change that names no parent stays where it was.
    add(factory, "story", "Violin", body=NEW_BODY | {"outcome": "Clear music"})

    text = read_part(factory).text
    in_order = [
        "New harbor text",
        "Lantern text",
        "Meadow text",
        "New walnut text",
        "Copper text",
        "New outcome",
        "Kettle",
        "Clear music",
        "Violin",
    ]
    assert_once_in_order(text, in_order)
    for old in ("Old harbor text", "Old walnut text", "Old outcome"):
        assert old not in text


def test_only_what_is_approved_is_shown(factory, effort_id):
    """A proposal that is waiting or was rejected looks like approved work."""
    for kind, name in (("goal", "Meadow"), ("epic", "Walnut"), ("story", "Violin")):
        propose(factory, kind, name, None if kind == "goal" else effort_id)
        rejected_id = propose(factory, kind, f"Refused {kind}")
        ledger.reject_proposal(factory.owner, rejected_id, factory.person_id, "No")
    propose(factory, "goal", "Harbor", body={"text": "A text I did not approve"})

    text = read_part(factory).text
    assert describe("Harbor") in text
    for hidden in ("Meadow", "Walnut", "Violin", "Refused", "I did not approve"):
        assert hidden not in text


def test_long_texts_and_special_characters_are_shown_in_full(factory):
    """A text is cut short, or its special characters are lost as markup."""
    long_text = "Totals where a < b & <img src=x> stay. " + "Another sentence. " * 100
    goal_text, effort_text = f"{long_text}Goal's end", f"{long_text}Effort's end"
    outcome = 'You see "a < b" & <i>c</i> '.ljust(139, "x") + "."
    goal_id = add(factory, "goal", "Sums & <b>more</b>", body={"text": goal_text})
    effort_id = add(factory, "epic", "Adding <fast>", goal_id, {"text": effort_text})
    add(factory, "story", "Add <two>", effort_id, NEW_BODY | {"outcome": outcome})

    part = read_part(factory)
    assert_once_in_order(
        part.text,
        [
            "Sums & <b>more</b>",
            goal_text,
            "Adding <fast>",
            effort_text,
            outcome,
            "Add <two>",
        ],
    )
    assert outcome in part.bold


def test_every_finished_story_is_shown_however_old(factory, effort_id):
    """The map stops at the newest 15 stories, or the list under Done grows too."""
    names = [f"Story {letter}" for letter in "ABCDEFGHIJKLMNOPQ"]
    for name in names:
        body = OLD_BODY | {"after": f"Result {name[-1]}"}
        add(factory, "story", name, effort_id, body)
        end_story(factory)

    text = read_part(factory).text
    assert re.findall(r"Story [A-Z]\b", text) == names
    done = read_part(factory, "Done").text
    shown = [name for name in names if re.search(rf"{name}\b", done)]
    assert shown == names[-DONE_STORIES_SHOWN:]


def test_only_the_outcome_is_bold_between_the_state_and_the_name(factory, effort_id):
    """The outcome is not the bold line, or the name comes before it."""
    add(factory, "story", "Kettle", effort_id)

    part = read_part(factory)
    assert promise("Kettle") in part.bold
    assert not [text for text in part.bold if "Kettle" in text or "queued" in text]
    in_order = ["Opener", "queued", promise("Kettle"), "Kettle"]
    assert_once_in_order(part.text, in_order)


@pytest.mark.parametrize(
    ("after", "line"),
    [
        # Copied from the story that let the owner open a step.
        (
            "On the status page, each step has its own row. I can open it.",
            "On the status page, each step has its own row.",
        ),
        ("A run costs $1.50 now. It was more.", "A run costs $1.50 now."),
        ("Sums are done for me!\nI only read them.", "Sums are done for me!"),
        ("Sums are done for me.", "Sums are done for me."),
        ("Sums are done for me", "Sums are done for me"),
    ],
    ids=["two sentences", "amount", "new line", "one sentence", "no full stop"],
)
def test_a_story_without_an_outcome_shows_the_first_sentence_of_after(
    factory, effort_id, after, line
):
    """An old story has an empty line, its whole text, or a sentence cut in two."""
    add(factory, "story", "Kettle", effort_id, OLD_BODY | {"after": after})

    part = read_part(factory)
    assert line in part.bold
    assert re.match(r"\W*Kettle", read_between(part.text, line)), part.text


@pytest.mark.parametrize(
    ("stage", "state"),
    [
        ("architecture_check", "queued"),
        ("test_writing", "running"),
        ("building", "blocked"),
        ("reviewing", "running"),
        ("demo", "waiting on you"),
        ("merging", "blocked"),
        ("architecture_record", "queued"),
        ("architecture_record", "waiting on you"),
    ],
)
def test_an_unfinished_story_shows_its_step_and_state(factory, effort_id, stage, state):
    """The step is off by one, the state is wrong, or step 7 already says merged."""
    add(factory, "story", "Kettle", effort_id)
    move_to(factory, stage)
    bring_into_state(factory, stage, state)

    shown = read_story_state(factory, "Kettle")
    assert STEP_NUMBER.findall(shown) == [str(list(STEPS).index(stage) + 1)], shown
    named = [name for name in STEPS.values() if re.search(rf"\b{name}\b", shown)]
    assert named == [STEPS[stage]]
    assert read_state(shown) == state
    assert not re.search(r"\bmerged\b|without merging", shown, re.IGNORECASE)


def test_a_finished_story_says_whether_it_merged(factory, effort_id):
    """An ended story looks merged, or a finished one still shows a step."""
    add(factory, "story", "Kettle", effort_id)
    merge_story(factory)
    add(factory, "story", "Violin", effort_id)
    move_to(factory, "reviewing")
    finish_job(factory, "waiting_on_owner", stage_if_approved="reviewing")
    factory.answer(approved=False)

    merged = read_story_state(factory, "Kettle")
    assert re.search(r"\bmerged\b", merged), merged
    assert "without" not in merged
    ended = read_between(read_part(factory).text, "Kettle", promise("Violin"))
    assert "ended without merging" in ended
    for shown in (merged, ended):
        assert not STEP_NUMBER.search(shown)


def test_a_queued_story_is_blocked_only_while_it_does_not_match_git(factory, effort_id):
    """A held back story says queued, or a solved mismatch still says blocked."""
    story_id = add(factory, "story", "Kettle", effort_id)
    mismatch = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])
    assert read_state(read_story_state(factory, "Kettle")) == "blocked"

    ledger.record_drift(factory.runner, [])
    assert read_state(read_story_state(factory, "Kettle")) == "queued"


def test_a_waiting_story_that_does_not_match_git_still_waits(factory, effort_id):
    """A mismatch with git hides that the story waits on the owner."""
    story_id = add(factory, "story", "Kettle", effort_id)
    bring_into_state(factory, "architecture_check", "waiting on you")
    mismatch = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])

    assert read_state(read_story_state(factory, "Kettle")) == "waiting on you"


def read_counts(text):
    return {
        words: re.findall(rf"\b(\d+) {words}\b", text)
        for words in ("merged", "under way", "ended without merging")
    }


def test_an_effort_counts_its_own_stories(factory, effort_id):
    """A story at step 7 counts as merged, or one that stopped is left out."""
    harbor = ledger.find_entity(factory.owner, "goal", "Harbor")
    walnut = add(factory, "epic", "Walnut", harbor)
    for name in ("Kettle", "Violin"):
        add(factory, "story", name, effort_id)
        merge_story(factory)
    add(factory, "story", "Saddle", effort_id)
    move_to(factory, "architecture_record")
    bring_into_state(factory, "architecture_record", "waiting on you")
    add(factory, "story", "Teapot", effort_id)
    bring_into_state(factory, "architecture_check", "blocked")
    add(factory, "story", "Ribbon", effort_id)
    bring_into_state(factory, "architecture_check", "running")
    add(factory, "story", "Anchor", walnut)

    text = read_part(factory).text
    lantern_counts = read_counts(read_between(text, "Lantern", "Walnut"))
    assert lantern_counts == {
        "merged": ["2"],
        "under way": ["3"],
        "ended without merging": ["1"],
    }
    walnut_text = read_between(text, "Walnut")
    assert read_counts(walnut_text) == {
        "merged": ["0"],
        "under way": ["1"],
        "ended without merging": [],
    }
    assert "without merging" not in walnut_text


@pytest.mark.usefixtures("effort_id")
def test_an_empty_goal_and_an_empty_effort_say_so(factory):
    """An empty goal or effort shows nothing, or one with content says it is empty."""
    meadow = add(factory, "goal", "Meadow")
    add(factory, "epic", "Walnut", meadow)
    add(factory, "goal", "Island")

    text = read_part(factory).text
    assert " yet" not in read_between(text, "Harbor", "Meadow")
    in_meadow = read_between(text, "Meadow", "Island")
    assert "No stories yet" in read_between(in_meadow, "Walnut")
    assert "No efforts yet" not in in_meadow
    in_island = read_between(text, "Island")
    assert "No efforts yet" in in_island
    assert "No stories yet" not in in_island


def says_it_lacks(text, parent):
    pattern = rf"\b(?:no|without)\b[^.]{{0,20}}\b{parent}\b"
    return re.search(pattern, text, re.IGNORECASE) is not None


def test_work_without_a_parent_is_in_a_last_group(factory):
    """An effort without a goal or a story without an effort is left out."""
    workstream_id = ledger.register_entity(factory.owner, "workstream", "Factory")
    # Approved before the goal, and still shown after it.
    walnut = add(factory, "epic", "Walnut", workstream_id)
    add(factory, "epic", "Copper")
    add(factory, "story", "Violin", walnut)
    add(factory, "story", "Teapot")
    add(factory, "story", "Ribbon", workstream_id)
    goal_id = add(factory, "goal", "Harbor")
    add(factory, "story", "Anchor", goal_id)
    effort_id = add(factory, "epic", "Lantern", goal_id)
    add(factory, "story", "Kettle", effort_id)

    text = read_part(factory).text
    last_group = read_between(text, "Kettle")
    assert_once_in_order(last_group, [describe("Walnut"), describe("Copper")])
    assert_once_in_order(last_group, [describe("Walnut"), promise("Violin"), "Violin"])
    loose = [promise("Teapot"), "Teapot", "Ribbon", "Anchor"]
    assert_once_in_order(last_group, loose)
    before = text.split("Kettle")[0]
    for name in ("Walnut", "Copper", "Violin", "Teapot", "Ribbon", "Anchor"):
        assert name not in before
    assert says_it_lacks(last_group, "goal")
    assert says_it_lacks(last_group, "effort")


def test_the_last_group_is_absent_when_everything_has_a_parent(factory, effort_id):
    """The page always says that something is missing."""
    add(factory, "story", "Kettle", effort_id)

    text = read_part(factory).text
    assert "Kettle" in text
    assert not says_it_lacks(text, "goal")
    assert not says_it_lacks(text, "effort")
