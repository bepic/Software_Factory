"""A story from the planner explains itself before the owner approves it.

The planner is a stand-in here, and it talks to the factory in a real conversation.
The story doesn't name the fields that hold the new parts, so these tests do. They
are fields of the story's body, next to criteria, demoable, before and after:

- outcome, explanation and why_now: text
- worked_when: a list of texts, at least one
- unsure_about: a list of texts, which may be empty
- choices: a list, which may be empty. Each choice has the texts question, pick,
  pick_means, alternative and alternative_means.
"""

import json
import re

import pytest
from project import GOOD_SCRIPT
from test_story_path import read_page

from factory import ledger
from factory.ledger import Draft
from factory.planning import hold_conversation

OLD_BODY = {
    "criteria": ["The sum of two numbers is right", "Text is turned away"],
    "demoable": True,
    "before": "Sums are done by hand",
    "after": "Sums are done for me",
}
FIRST_CHOICE = {
    "question": "Where do sums appear?",
    "pick": "On the front page",
    "pick_means": "You see them at once",
    "alternative": "In a file",
    "alternative_means": "You keep them for later",
}
SECOND_CHOICE = {
    "question": "How large can numbers be?",
    "pick": "Up to a million",
    "pick_means": "Big orders need splitting",
    "alternative": "Without a limit",
    "alternative_means": "Mistyped numbers slip through",
}
NEW_PARTS = {
    "outcome": "You get totals without a calculator.",
    "explanation": "The factory adds two numbers for you, like a till does.",
    "why_now": "Invoices start next week.",
    "worked_when": ["You type 1 and 2 and see 3", "The invoice total is right"],
    "unsure_about": ["Whether cents matter", "Whether refunds are negative"],
    "choices": [FIRST_CHOICE, SECOND_CHOICE],
}
NEW_BODY = OLD_BODY | NEW_PARTS

# How a refusal may write the name of each part.
PART_NAMES = {
    "outcome": r"outcome",
    "explanation": r"explanation",
    "why_now": r"why.now",
    "worked_when": r"worked.when",
    "unsure_about": r"unsure",
    "choices": r"choice",
}
NOTHING_UNSURE = "Nothing the planner knows of"
NO_CHOICES = "No choices to make"
TIME = r"\w{3} \w{3} \d+, \d\d:\d\d"

DOUBLE_TEST = """import calculator


def test_doubles():
    double = getattr(calculator, "double", None)
    assert double is not None, "calculator can't double"
    assert double(2) == 4
"""
DOUBLE = """def add(first, second):
    return first + second


def double(number):
    return add(number, number)
"""


def describe(kind, name, body, part_of=None):
    """Write a proposal the way the planner sends it."""
    return {
        "kind": kind,
        "name": name,
        "reason": "Asked for",
        "body": body,
        "part_of": part_of,
        "built_on": [],
    }


def reply(*proposals):
    answer = {"say": "Here", "proposals": list(proposals), "session": "session-1"}
    return {"say": [{"answer": answer}]}


def without(fields, name):
    return {key: value for key, value in fields.items() if key != name}


def find_named_parts(message):
    return {
        part
        for part, name in PART_NAMES.items()
        if re.search(name, message, re.IGNORECASE)
    }


def list_stored(factory):
    rows = factory.read("select name from factory.proposal order by id")
    return [row["name"] for row in rows]


def approve_newest(factory):
    [row] = factory.read("select max(id) as id from factory.proposal")
    ledger.approve_proposal(factory.owner, row["id"], factory.person_id)


def propose_old_story(factory, name, body):
    draft = Draft("story", name, body, "Asked for")
    return ledger.propose_as_person(factory.owner, factory.person_id, draft)


def find_waiting(factory, heading):
    """Return the entry with this heading under Waiting on you."""
    section = ""
    for element in read_page(factory).list_elements():
        if element.tag == "h2":
            section = element.read_text()
        titles = [
            child.read_text()
            for child in element.children
            if not isinstance(child, str) and child.tag == "h3"
        ]
        if section == "Waiting on you" and any(heading in title for title in titles):
            return element
    return None


def read_waiting(factory, heading):
    entry = find_waiting(factory, heading)
    assert entry is not None, f"{heading!r} is not waiting on the owner"
    return entry.read_text().replace("’", "'")


def read_labels(entry, texts):
    """Return what stands before each text. The texts must come in this order."""
    labels = []
    rest = entry
    for text in texts:
        assert text in rest, f"{text!r} is missing or out of order in: {entry}"
        label, rest = rest.split(text, 1)
        labels.append(label)
    return labels


def assert_plain_label(label):
    assert re.search(r"[A-Za-z]{2}", label), f"No label in words: {label!r}"
    assert "_" not in label, f"Not a plain label: {label!r}"


@pytest.fixture
def converse(factory, agent):
    """Hold a conversation with the scripted planner and return what was shown."""
    ledger.register_entity(factory.owner, "workstream", "Factory")

    def hold(*messages):
        shown = []
        waiting = iter(messages)
        hold_conversation(
            factory.runner,
            agent,
            factory.config,
            "Factory",
            lambda: next(waiting, None),
            shown.append,
        )
        return shown

    return hold


UNUSABLE = {
    "blank outcome": {"outcome": " "},
    "outcome on two lines": {"outcome": "You get totals.\nAnd sums."},
    "blank explanation": {"explanation": ""},
    "why now is not text": {"why_now": ["Invoices"]},
    "nothing shows it worked": {"worked_when": []},
    "blank sign that it worked": {"worked_when": [""]},
    "unsure is not a list": {"unsure_about": "Cents"},
    "choices is not a list": {"choices": "None"},
    "two alternatives": {
        "choices": [FIRST_CHOICE | {"alternative": ["In a file", "By mail"]}]
    },
} | {
    f"second choice without {field}": {
        "choices": [FIRST_CHOICE, without(SECOND_CHOICE, field)]
    }
    for field in FIRST_CHOICE
}


def list_spoiled_parts(body):
    return {part for part in NEW_PARTS if body.get(part) != NEW_PARTS[part]}


@pytest.mark.parametrize(
    "body",
    [
        *(pytest.param(without(NEW_BODY, part), id=f"no {part}") for part in NEW_PARTS),
        *(pytest.param(NEW_BODY | part, id=name) for name, part in UNUSABLE.items()),
        pytest.param(OLD_BODY, id="no new parts at all"),
        pytest.param(
            without(NEW_BODY, "why_now")
            | {"outcome": "a" * 141, "choices": [without(FIRST_CHOICE, "pick")]},
            id="missing and unusable parts together",
        ),
    ],
)
def test_an_incomplete_story_is_refused_by_naming_each_bad_part(
    factory, converse, body
):
    """An incomplete story is stored, or its refusal leaves the planner guessing."""
    factory.write_script(planning=[reply(describe("story", "Add", body)), reply()])
    shown = converse("Go", "Again")

    assert list_stored(factory) == []
    _, second_turn = factory.list_tasks("planning")
    [refusal] = second_turn["task"]["proposal_results"]
    assert refusal in shown
    assert find_named_parts(refusal) == list_spoiled_parts(body), refusal


def test_an_outcome_may_have_140_characters_and_no_more(factory, converse):
    """The limit on the outcome is off by one."""
    longest = describe("story", "Longest", NEW_BODY | {"outcome": "a" * 140})
    too_long = describe("story", "Too long", NEW_BODY | {"outcome": "a" * 141})
    factory.write_script(planning=[reply(longest, too_long)])
    converse("Go")

    assert list_stored(factory) == ["Longest"]


def test_a_waiting_story_shows_every_part_labeled_and_in_order(factory, converse):
    """A part is left out, unlabeled, out of order, or hidden until it is opened."""
    factory.write_script(planning=[reply(describe("story", "Add", NEW_BODY))])
    converse("Go")

    entry = read_waiting(factory, "New story: Add")
    labels = read_labels(
        entry,
        [
            NEW_PARTS["outcome"],
            NEW_PARTS["explanation"],
            NEW_PARTS["why_now"],
            *NEW_PARTS["worked_when"],
            *NEW_PARTS["unsure_about"],
            FIRST_CHOICE["question"],
            SECOND_CHOICE["question"],
            OLD_BODY["before"],
            OLD_BODY["after"],
            *OLD_BODY["criteria"],
        ],
    )
    outcome, explanation, why_now, worked, _, unsure, _, choices, *others = labels
    first_choice, second_choice, _, demoable, _ = others
    for label in (outcome, explanation, why_now, worked, unsure, choices):
        assert_plain_label(label)
    assert "Asked for" not in outcome, "The entry does not open with the outcome"
    assert "You'll know it worked when" in worked
    assert re.search(r"\bYes\b", demoable), "It doesn't say the owner can see it"
    for shown, choice in (
        (first_choice, FIRST_CHOICE),
        (second_choice, SECOND_CHOICE),
    ):
        for text in without(choice, "question").values():
            assert text in shown
        assert_plain_label(shown)
    assert NOTHING_UNSURE not in entry
    assert NO_CHOICES not in entry
    elements = find_waiting(factory, "New story: Add").list_elements()
    assert "details" not in [element.tag for element in elements]


def test_empty_lists_are_said_in_words(factory, converse):
    """An empty list is refused, or shown as a label with nothing after it."""
    body = NEW_BODY | {"unsure_about": [], "choices": []}
    factory.write_script(planning=[reply(describe("story", "Add", body))])
    converse("Go")

    entry = read_waiting(factory, "New story: Add")
    last_sign = NEW_PARTS["worked_when"][-1]
    labels = read_labels(
        entry, [last_sign, NOTHING_UNSURE, NO_CHOICES, OLD_BODY["before"]]
    )
    assert_plain_label(labels[1])
    assert_plain_label(labels[2])


def test_agents_get_the_doubts_but_not_the_other_new_parts(factory, converse):
    """An agent gets the owner's explanation, or is not told what is unsure."""
    old_body = OLD_BODY | {"demoable": False}
    propose_old_story(factory, "Add numbers", old_body)
    approve_newest(factory)
    double_test = {"write": {"tests/acceptance/test_double.py": DOUBLE_TEST}}
    double = {"write": {"calculator.py": DOUBLE}}
    new_story = describe("story", "Double", NEW_BODY | {"demoable": False})
    script = {
        "test_writing": [*GOOD_SCRIPT["test_writing"], double_test],
        "building": [*GOOD_SCRIPT["building"], double],
        "planning": [reply(new_story)],
    }
    factory.run(**script)
    converse("Go")
    approve_newest(factory)
    factory.run(**script)

    assert {job["state"] for job in factory.list_jobs()} == {"passed"}
    for_the_owner = [
        *(NEW_PARTS[part] for part in ("outcome", "explanation", "why_now")),
        *NEW_PARTS["worked_when"],
        *FIRST_CHOICE.values(),
        *SECOND_CHOICE.values(),
    ]
    for stage in (
        "architecture_check",
        "test_writing",
        "building",
        "reviewing",
        "architecture_record",
    ):
        old_task, new_task = [entry["task"] for entry in factory.list_tasks(stage)]
        # A story from before still reaches the agents as it was approved.
        assert old_task["story"] == old_body
        assert {name: new_task["story"].get(name) for name in old_body} == old_body
        received = json.dumps(new_task)
        for doubt in NEW_PARTS["unsure_about"]:
            assert doubt in received, f"{stage} is not told: {doubt}"
        leaked = [text for text in for_the_owner if text in received]
        assert leaked == [], f"{stage} is given what is only for the owner"


def test_an_old_waiting_story_looks_the_same_next_to_a_new_one(factory, converse):
    """A story from before gets empty labels or a new order, or breaks the page."""
    old_id = propose_old_story(factory, "Old", OLD_BODY)
    factory.write_script(planning=[reply(describe("story", "New", NEW_BODY))])
    converse("Go")

    assert "You'll know it worked when" in read_waiting(factory, "New story: New")
    # Copied from the page as it was before stories explained themselves.
    expected = (
        rf"New story: Old · from Test owner, {TIME} Asked for "
        r"After Sums are done for me Before Sums are done by hand "
        r"Criteria The sum of two numbers is right Text is turned away "
        rf"Demoable Yes factory approve p{old_id} "
        rf'factory decline p{old_id} "reason"'
    )
    entry = read_waiting(factory, "New story: Old")
    assert re.fullmatch(expected, entry), entry


def test_goals_and_efforts_need_no_new_parts(factory, converse):
    """The parts a story needs are also asked of goals and efforts."""
    workstream = {"kind": "workstream", "name": "Factory"}
    goal = describe("goal", "Quick sums", {"text": "Sums take a second"}, workstream)
    parent = {"kind": "goal", "name": "Quick sums"}
    epic = describe("epic", "Adding", {"text": "I can add"}, parent)
    story = describe("story", "Add", OLD_BODY)
    factory.write_script(planning=[reply(goal), reply(epic, story)])
    converse("Go")
    approve_newest(factory)
    converse("Next")

    # Only the story is held to the new parts.
    assert list_stored(factory) == ["Quick sums", "Adding"]
    # Copied from the page as it was before stories explained themselves.
    expected = (
        rf"New epic: Adding · from planner, {TIME} Asked for Text I can add "
        r'factory approve p\d+ factory decline p\d+ "reason"'
    )
    entry = read_waiting(factory, "New epic: Adding")
    assert re.fullmatch(expected, entry), entry
