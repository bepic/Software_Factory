"""The owner answers the question about size with a change, which the lead makes first.

Real stories run here with stand-in agents. Most tests store the answer in the form
that the story names: an approval whose reason starts with "Change before the review: ".
test_change_on_the_page.py covers how the status page shows it.
"""

from pathlib import Path

import pytest
from project import WRITE_TEST, run_command, say
from shown_page import ShownPage
from test_agent_explanation import write_calculator
from test_agent_sentence import write_take
from test_open_step import read_attempts
from test_step_line import ask, load_source, record
from test_story_path import add_story, move_to

from factory import ledger
from factory.ledger import Draft
from factory.runner import run_until_idle

OPENING = "Change before the review: "
HANDOVER = "The owner's change goes to the lead before the review"
# The last line starts like a stored answer, and must still reach the agents.
NOTE = 'Say "sum" & {total}, not <b>add</b>.\nChange before the review: only that'
SIZE_QUESTION = {"evidence": {"asked_about_size": True}}
ROUTE_TO_BUILD = [("architecture_check", 0, "passed"), ("test_writing", 0, "passed")]
ROUTE_AFTER_REVIEW = [
    ("demo", 0, "passed"),
    ("merging", 0, "passed"),
    ("architecture_record", 0, "passed"),
]


def tell_lead(note):
    return (
        f"The owner asked for this change before the review: {note}. "
        "Make it, or keep it if it is already made."
    )


def tell_reviewer(note):
    return (
        f"The owner asked for this change before the review: {note}. "
        "Check that it was made. Answer `failed` if it wasn't."
    )


def go_on(factory):
    run_until_idle(factory.runner, factory.config)


def run_to_size_question(factory, **script):
    """Run until the question about size. Each build differs from the last one."""
    object.__setattr__(factory.config, "max_changed_lines", 5)
    takes = {"building": [write_take(number) for number in range(1, 6)]}
    factory.run(**takes | script)
    assert factory.last_verdict()["evidence"].get("asked_about_size")


def request_change(factory, note=NOTE):
    factory.answer(approved=True, reason=OPENING + note)


def list_fields(factory, stage):
    """List what each task of a stage says from the owner, None if nothing."""
    tasks = [entry["task"] for entry in factory.list_tasks(stage)]
    return [task.get("from_the_owner") for task in tasks]


def count_handovers(factory):
    verdicts = factory.read("select * from factory.verdict")
    return sum(verdict["reason"] == HANDOVER for verdict in verdicts)


def add_question(factory, name, stage, result="waiting_on_owner", **what_follows):
    """Let a new story stop for the owner at a stage, and return the item's number."""
    add_story(factory, name)
    move_to(factory, stage)
    record(factory, result, **what_follows)
    return factory.list_jobs()[-1]["id"]


def add_size_question(factory, name="Large"):
    return add_question(factory, name, "building", **ask("reviewing", **SIZE_QUESTION))


def read_records(factory):
    tables = ("verdict", "job", "job_event", "proposal", "entity_version")
    return {table: factory.read(f"select * from factory.{table}") for table in tables}


def run_change(factory, logins, item, note):
    finished = run_command(factory, logins, "change", item, note)
    return (finished.stdout + finished.stderr).strip()


def test_the_command_answers_the_question_with_a_change(factory, logins):
    """The command is missing, changes the note, or leaves the page as it was."""
    job_id = add_size_question(factory)

    said = run_change(factory, logins, f"j{job_id}", NOTE)

    expected = f"Change requested for j{job_id}. The lead makes it before the review."
    assert said == expected
    answer = factory.last_verdict()
    assert (answer["job_id"], answer["result"]) == (job_id, "passed")
    assert answer["given_by_id"] == factory.person_id
    assert answer["reason"] == OPENING + NOTE
    assert "You asked for a change" in factory.config.status_page.read_text()


def test_the_command_refuses_every_other_item(factory, logins):
    """A change to a demo, a proposal or an old question counts as an approval."""
    answered = add_size_question(factory, "Answered")
    factory.answer(approved=True)
    # Its next job would be claimed before those of the other stories.
    record(factory, "blocked", **ask("reviewing"))
    others = {
        "answered": answered,
        "blocked": factory.list_jobs()[-1]["id"],
        "demo": add_question(factory, "Demo", "demo", **ask("merging")),
        "agent": add_question(factory, "Unclear", "building", **ask("building")),
    }
    waiting = add_size_question(factory)
    draft = Draft("goal", "Waits", {"text": "Later"}, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    items = [f"j{job_id}" for job_id in others.values()]
    # The number of the question about size, behind the letter of something else.
    items += [f"p{proposal_id}", f"p{waiting}", f"e{waiting}", "j999", "x1"]
    before = read_records(factory)

    said = {item: run_change(factory, logins, item, "Shorter") for item in items}

    assert said == {
        item: "Only a waiting question about size takes a change. "
        f"Use approve or decline for {item}."
        for item in items
    }
    assert read_records(factory) == before


def test_the_command_refuses_an_empty_note(factory, logins):
    """The lead is sent to make a change that nobody described."""
    job_id = add_size_question(factory)
    before = read_records(factory)

    assert run_change(factory, logins, f"j{job_id}", "") == "Say what to change."
    assert read_records(factory) == before


@pytest.mark.parametrize("trouble", ["none", "interrupted", "blocked"])
def test_the_lead_is_the_next_agent_after_a_change(story, trouble):
    """The reviewer runs first, or trouble loses or repeats the handover."""
    run_to_size_question(story)
    request_change(story)
    if trouble == "interrupted":
        # A stopped runner leaves its job claimed under its name.
        ledger.claim_job(story.runner, story.config.runner_name)
    if trouble == "blocked":
        working = story.config.commands.install
        story.change_command("install", ["no-such-command"])
        go_on(story)
        assert story.list_stages()[-1][2] == "blocked"
        story.change_command("install", working)
        story.answer(approved=True)
    go_on(story)

    assert [run["stage"] for run in story.list_runs()] == [
        "architecture_check",
        "test_writing",
        "building",
        "building",
        "reviewing",
        "architecture_record",
    ]
    assert story.list_tasks("building")[1]["task"]["fix_round"] == 0
    assert count_handovers(story) == 1
    assert ShownPage(load_source(story)).read_shown().count(HANDOVER) == 1


def test_a_change_leaves_both_fix_rounds(story):
    """The change uses a round, skips the checks, or is handed over once more."""
    wrong = [
        write_calculator(f"def add(first, second):\n    return {number}\n")
        for number in (7, 8, 9)
    ]
    run_to_size_question(story, building=[write_take(1), *wrong, write_take(2)])
    request_change(story)
    go_on(story)

    handed_over = [("building", 0, "passed"), ("reviewing", 0, "failed")]
    refused = [("building", 0, "failed"), ("building", 1, "failed")]
    route = [*ROUTE_TO_BUILD, *handed_over, *refused]
    assert story.list_stages() == [*route, ("building", 2, "waiting_on_owner")]

    story.answer(approved=True)
    go_on(story)
    assert story.list_stages() == [
        *route,
        ("building", 2, "passed"),
        ("building", 0, "passed"),
        ("reviewing", 0, "passed"),
        *ROUTE_AFTER_REVIEW,
    ]


def test_every_later_task_has_the_change(factory):
    """A later round, or the work after a declined demo, forgets the change."""
    add_story(factory)
    run_to_size_question(factory, reviewing=[say("failed", "Unclear", ["Name it"])])
    request_change(factory)
    go_on(factory)
    assert factory.list_stages()[-1] == ("demo", 1, "waiting_on_owner")
    factory.answer(approved=False, reason="Wrong place")
    go_on(factory)

    lead, reviewer = tell_lead(NOTE), tell_reviewer(NOTE)
    assert list_fields(factory, "building") == [None, lead, lead, lead]
    assert list_fields(factory, "reviewing") == [reviewer, reviewer, reviewer]
    assert count_handovers(factory) == 1
    assert factory.list_stages()[-1] == ("demo", 0, "waiting_on_owner")


def test_a_remark_with_an_approval_is_not_a_request(factory):
    """A remark sends the story back, or an approval without one looks like one."""
    remark = "Fine as one. Change before the review: nothing"
    # The first story isn't large. All three wait at their demo, so none is merged.
    for name in ("Small", "Large", "Remarked"):
        add_story(factory, name)
        takes = [write_take(number) for number in (1, 2, 3)]
        factory.run(test_writing=[WRITE_TEST] * 3, building=takes)
        object.__setattr__(factory.config, "max_changed_lines", 5)
        if name != "Small":
            item = f"j{factory.list_jobs()[-1]['id']}"
            reason = remark if name == "Remarked" else None
            ledger.decide(factory.owner, item, factory.person_id, True, reason)
            go_on(factory)

    assert len(factory.list_tasks("building")) == 3
    assert list_fields(factory, "reviewing") == [
        None,
        None,
        f"The owner approved the size with this remark: {remark}. It is not a "
        "request. Don't answer `failed` only because of it.",
    ]
    [attempt] = read_attempts(factory, "building", "Remarked")
    assert f"You approved: {remark}" in attempt


def test_only_the_question_about_size_takes_a_change(story):
    """An answer to an agent's question that starts with the same words is one too."""
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(
        architecture_check=[say("ask_owner", "Which sums?")],
        building=[write_take(1), write_take(2)],
        reviewing=[say("ask_owner", "Is this the goal?")],
    )
    for note in ("first", "second", "third"):
        request_change(story, note)
        go_on(story)

    assert list_fields(story, "building") == [None, tell_lead("second")]
    assert list_fields(story, "reviewing") == [tell_reviewer("second")] * 2
    assert count_handovers(story) == 1
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")
    attempt = read_attempts(story, "reviewing")[0]
    assert f"You approved: {OPENING}third" in attempt


def test_the_documents_explain_a_change():
    """The owner can't find the command, or takes a remark for a change.

    In docs/v1.md it reads the paragraphs that name `factory change` or a remark.
    """
    root = Path(__file__).parents[2]
    assert "./factory change j" in (root / "README.md").read_text()

    paragraphs = (root / "docs" / "v1.md").read_text().split("\n\n")
    about_changes = [
        " ".join(paragraph.split())
        for paragraph in paragraphs
        if "factory change" in paragraph or "remark" in paragraph
    ]
    for words in ("factory change", "remark", "fix round"):
        assert words in " ".join(about_changes), f"docs/v1.md doesn't explain {words!r}"
