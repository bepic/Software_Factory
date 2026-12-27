"""Each story on the status page shows its seven steps and the state of each.

These tests read the page as text, so a state shown only by color, a style or an
attribute counts as missing. They expect the seven steps of a story in an element
of their own, under the heading with the story's name. Each step's name is
followed by its state, in the words of the story's criteria.
"""

import re
from html.parser import HTMLParser

import pytest

from factory import ledger
from factory.ledger import Draft, NextJob, Result
from factory.status_page import write_status_page

STEPS = {
    "architecture_check": "Check against decisions",
    "test_writing": "Write tests",
    "building": "Build",
    "reviewing": "Review",
    "demo": "Pull request and demo",
    "merging": "Merge",
    "architecture_record": "Record what changed",
}
SEVEN_STEPS = re.compile(
    r"(.*?)".join(rf"\b{name}\b" for name in STEPS.values()) + "(.*)"
)
SECTION_OF_STATE = {
    "queued": "Running",
    "running": "Running",
    "waiting on you": "Waiting on you",
    "blocked": "Blocked",
}
STATES = ["done", "still to come", "stopped", *SECTION_OF_STATE]
TAGS_WITHOUT_END = {"meta", "br", "hr", "img", "link", "input", "wbr"}


class Element:
    def __init__(self, tag):
        self.tag = tag
        self.children = []

    def read_text(self):
        parts = [
            child if isinstance(child, str) else child.read_text()
            for child in self.children
            if isinstance(child, str) or child.tag != "style"
        ]
        return " ".join(" ".join(parts).split())

    def list_elements(self):
        """List this element and all inside it, in the order of the page."""
        inside = [child for child in self.children if isinstance(child, Element)]
        return [self] + [found for child in inside for found in child.list_elements()]

    def is_path(self):
        """Tell whether this is the smallest element with all seven steps."""
        return [
            element
            for element in self.list_elements()
            if SEVEN_STEPS.search(element.read_text())
        ] == [self]


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.open_elements = [Element("page")]

    def handle_starttag(self, tag, attrs):  # noqa: ARG002
        element = Element(tag)
        self.open_elements[-1].children.append(element)
        if tag not in TAGS_WITHOUT_END:
            self.open_elements.append(element)

    def handle_endtag(self, tag):
        if tag in [element.tag for element in self.open_elements]:
            while self.open_elements.pop().tag != tag:
                continue

    def handle_data(self, data):
        self.open_elements[-1].children.append(data)


def read_page(factory):
    write_status_page(factory.runner, factory.config.status_page)
    parser = PageParser()
    parser.feed(factory.config.status_page.read_text())
    return parser.open_elements[0]


def read_path(factory, section, story_name):
    """Return the text that follows each step's name in a story's entry."""
    current_section = heading = ""
    for element in read_page(factory).list_elements():
        if element.tag == "h2":
            current_section = element.read_text()
        if element.tag in ("h2", "h3"):
            heading = element.read_text()
        is_wanted = current_section.startswith(section) and story_name in heading
        if is_wanted and element.is_path():
            details = SEVEN_STEPS.search(element.read_text()).groups()
            return dict(zip(STEPS.values(), details, strict=True))
    return None


def read_shown_path(factory, section, story_name="Add numbers"):
    path = read_path(factory, section, story_name)
    assert path is not None, (
        f'"{story_name}" does not show the seven steps in order under {section}'
    )
    return path


def read_state(text):
    """Name the state in a step's text. A step with two states is a mistake."""
    found = [
        state
        for state in STATES
        if re.search(rf"(?<!\bnot )\b{state}\b", text, flags=re.IGNORECASE)
    ]
    return " and ".join(found) or f"no known state: {text!r}"


def read_states(path):
    return {name: read_state(text) for name, text in path.items()}


def expect_states(current_stage, current_state):
    """Everything before the current step is done and the rest is to come."""
    position = list(STEPS).index(current_stage)
    states = ["done"] * position + [current_state]
    states += ["still to come"] * (len(STEPS) - len(states))
    return dict(zip(STEPS.values(), states, strict=True))


def add_story(factory, name="Add numbers"):
    """Approve a story, which queues its first job."""
    body = {"criteria": ["Adds"], "demoable": True, "before": "No", "after": "Yes"}
    draft = Draft("story", name, body, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    ledger.approve_proposal(factory.owner, proposal_id, factory.person_id)
    return ledger.find_entity(factory.owner, "story", name)


def finish_job(factory, result, **what_follows):
    job_id = ledger.claim_job(factory.runner, "test runner")
    outcome = Result(result, "Because", **what_follows)
    ledger.record_result(factory.runner, job_id, outcome, run_id=None)


def move_to(factory, stage, fix_round=0):
    """Pass every job before a stage, so that the stage is queued."""
    stages = list(STEPS)
    for next_stage in stages[1 : stages.index(stage) + 1]:
        finish_job(factory, "passed", next_job=NextJob(next_stage, fix_round))


def bring_into_state(factory, stage, state):
    """Take a queued job on to the state it should be shown in."""
    if state == "running":
        ledger.claim_job(factory.runner, "test runner")
    elif state == "waiting on you":
        finish_job(factory, "waiting_on_owner", stage_if_approved=stage)
    elif state == "blocked":
        finish_job(factory, "blocked", stage_if_approved=stage)


def test_stories_in_every_section_show_the_same_seven_steps(factory):
    add_story(factory, "Finished story")
    move_to(factory, "architecture_record")
    finish_job(factory, "passed")
    # The queued story comes last, because the oldest queued job is claimed first.
    for state in ("waiting on you", "blocked", "running", "queued"):
        add_story(factory, f"Story {state}")
        bring_into_state(factory, "architecture_check", state)

    read_shown_path(factory, "Done", "Finished story")
    for state, section in SECTION_OF_STATE.items():
        read_shown_path(factory, section, f"Story {state}")


@pytest.mark.parametrize("state", SECTION_OF_STATE)
@pytest.mark.parametrize("stage", STEPS)
def test_an_unfinished_story_shows_done_current_and_coming_steps(factory, stage, state):
    add_story(factory)
    move_to(factory, stage)
    bring_into_state(factory, stage, state)

    path = read_shown_path(factory, SECTION_OF_STATE[state])
    assert read_states(path) == expect_states(stage, state)


def test_a_story_the_reviewer_sends_back_is_on_build_again(factory):
    add_story(factory)
    move_to(factory, "reviewing")
    finish_job(factory, "failed", next_job=NextJob("building", 1))

    path = read_shown_path(factory, "Running")
    assert read_states(path) == expect_states("building", "queued")


def test_a_story_declined_at_its_demo_is_on_build_again(factory):
    add_story(factory)
    move_to(factory, "demo")
    finish_job(
        factory,
        "waiting_on_owner",
        stage_if_approved="merging",
        stage_if_declined="building",
    )
    factory.answer(approved=False)

    path = read_shown_path(factory, "Running")
    assert read_states(path) == expect_states("building", "queued")


@pytest.mark.parametrize(
    ("stage", "fix_round", "state"),
    [
        ("test_writing", 1, "queued"),
        ("building", 1, "queued"),
        ("building", 2, "running"),
        ("building", 2, "waiting on you"),
        ("building", 2, "blocked"),
        ("reviewing", 1, "running"),
    ],
)
def test_the_current_step_shows_the_number_of_the_fix_round(
    factory, stage, fix_round, state
):
    add_story(factory)
    move_to(factory, stage, fix_round)
    bring_into_state(factory, stage, state)

    path = read_shown_path(factory, SECTION_OF_STATE[state])
    assert re.search(rf"\bround {fix_round}\b", path[STEPS[stage]], re.IGNORECASE)
    assert read_states(path) == expect_states(stage, state)


def test_a_completed_story_shows_all_seven_steps_as_done(story):
    story.run()

    path = read_shown_path(story, "Done")
    assert read_states(path) == dict.fromkeys(STEPS.values(), "done")


@pytest.mark.parametrize(
    "stage", ["architecture_check", "building", "architecture_record"]
)
def test_a_story_that_ended_early_shows_where_it_stopped(factory, stage):
    add_story(factory)
    move_to(factory, stage)
    finish_job(factory, "waiting_on_owner", stage_if_approved=stage)
    factory.answer(approved=False)

    path = read_shown_path(factory, "Done")
    position = list(STEPS).index(stage)
    states = list(read_states(path).values())
    assert states[: position + 1] == ["done"] * position + ["stopped"]
    for name in list(STEPS.values())[position + 1 :]:
        assert re.search(r"\w", path[name]), f"{name} has no state in words"
        assert "done" not in read_state(path[name])


def test_a_queued_story_that_does_not_match_git_is_blocked(factory):
    story_id = add_story(factory)
    move_to(factory, "building", fix_round=1)
    mismatch = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])

    path = read_shown_path(factory, "Blocked")
    assert read_states(path) == expect_states("building", "blocked")
    assert re.search(r"\bround 1\b", path["Build"], re.IGNORECASE)
