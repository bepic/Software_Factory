import re
import sys
from datetime import timedelta
from decimal import Decimal
from html import unescape

import psycopg
import pytest
from project import ADD, WRITE_CODE, run_command, say

from factory import ledger
from factory.ledger import Draft
from factory.runner import run_until_idle
from factory.stages import STAGES
from factory.status import read_status
from factory.status_page import (
    STEP_NAMES,
    _find_outcome,
    _show_duration,
    write_status_page,
)
from factory.story_parts import CHOICE_FIELDS


def read_page(factory):
    write_status_page(factory.runner, factory.config.status_page)
    page = factory.config.status_page.read_text()
    text = re.sub(r"<(style|script)>.*?</\1>|<[^>]+>", " ", page, flags=re.S)
    return " ".join(text.split())


def read_section(factory, title, next_title):
    return read_page(factory).split(title, 1)[1].split(next_title, 1)[0]


def propose(factory, name="Language", text="Python"):
    draft = Draft("decision", name, {"text": text}, "We need one")
    return ledger.propose_as_person(factory.owner, factory.person_id, draft)


def test_a_proposal_waits_with_the_command_that_approves_it(factory):
    proposal_id = propose(factory)

    waiting = read_section(factory, "Waiting on you", "Blocked")
    assert "New decision: Language" in waiting
    assert f"factory approve p{proposal_id}" in waiting

    ledger.decide(factory.owner, f"p{proposal_id}", factory.person_id, True)
    waiting = read_section(factory, "Waiting on you", "Blocked").strip()
    assert waiting == "What needs your answer before it can go on. Nothing."


def test_a_change_shows_what_it_replaces(factory):
    ledger.decide(factory.owner, f"p{propose(factory)}", factory.person_id, True)
    propose(factory, text="Go")

    waiting = read_section(factory, "Waiting on you", "Blocked")
    assert "Change decision: Language" in waiting
    assert re.search(r"Go .*It replaces: .*Python", waiting)


@pytest.mark.usefixtures("story_id")
def test_a_demo_waits_with_before_and_after(factory):
    opened = [sys.executable, "-c", "print('https://github.com/a/b/pull/1')"]
    factory.change_command("open_pull_request", opened)
    factory.run()

    waiting = read_section(factory, "Waiting on you", "Blocked")
    job_id = factory.list_jobs()[-1]["id"]
    assert "Nothing is stored" in waiting and "The proposal is stored" in waiting
    assert f"factory approve j{job_id}" in waiting
    assert 'href="https://github.com/a/b/pull/1"' in (
        factory.config.status_page.read_text()
    )


def test_blocked_and_done_stories_show_where_they_ended(story):
    story.change_command("merge", ["no-such-command"])
    story.run()
    assert "Merging failed" in read_section(story, "Blocked", "Running")

    story.change_command(
        "merge", ["git", "-C", "{repository}", "merge", "--ff", "{branch}"]
    )
    story.answer(approved=True)
    run_until_idle(story.runner, story.config)
    assert "Add numbers · merged" in read_section(story, "Done", "Cost by")


def test_troubles_are_told_in_the_order_they_happened(story):
    """A second trouble at the review is told before the build's between the two."""
    wrong = {"write": {"calculator.py": "def add(a, b):\n    return 0\n"}}
    story.run(
        building=[WRITE_CODE, wrong, WRITE_CODE],
        reviewing=[say("failed"), say("failed")],
    )
    story.answer(approved=False)

    card = unescape(read_section(story, "Factory health", "Extra cost"))
    assert card.endswith(
        "Broke at: Build, Review. "
        "The reviewer found something to fix, so it went back to the lead. "
        "The factory didn't accept the work, so it went back to the lead. "
        "The reviewer found something to fix, but no fix rounds were left, so the "
        "factory asked you. "
    )


def test_the_steps_on_the_page_are_the_stages_the_runner_uses():
    assert list(STEP_NAMES) == list(STAGES)


@pytest.mark.usefixtures("story_id")
def test_a_waiting_story_that_does_not_match_git_still_waits_on_the_owner(factory):
    factory.run()
    [story] = ledger.list_story_states(factory.runner)
    mismatch = {"story_id": story["story_id"], "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])

    blocked = read_section(factory, "Blocked", "Running")
    assert "The branch has moved" in blocked
    assert "Pull request and demo: current, waiting on you" in blocked


def test_a_branch_without_a_story_shows_no_path(factory):
    stray = {"story_id": None, "detail": "Branch story-9 belongs to no story"}
    ledger.record_drift(factory.runner, [stray])

    blocked = read_section(factory, "Blocked", "Running")
    assert "Branch story-9 belongs to no story" in blocked
    assert "Check against decisions" not in blocked


def test_a_queued_story_says_when_the_runner_is_off(story, logins):
    assert "The runner is off" in read_section(story, "Running", "Changed")

    with ledger.connect(logins.runner) as other:
        ledger.hold_runner_name(other, "test runner")
        assert "The runner is off" not in read_page(story)


def test_only_changes_since_the_last_look_are_listed(factory):
    propose(factory, name="Old news")
    ledger.mark_viewed(factory.owner, factory.person_id)
    propose(factory, name="Fresh news")

    changes = read_section(factory, "Changed since", "Done")
    assert "Fresh news" in changes
    assert "Old news" not in changes


def test_names_from_agents_cannot_add_markup(factory):
    propose(factory, name="<script>x</script>", text="<img src=x>")
    write_status_page(factory.runner, factory.config.status_page)

    page = factory.config.status_page.read_text()
    # The page has one script of its own.
    assert page.count("<script") == 1
    assert "<script>x" not in page
    assert "<img" not in page


def test_what_an_attempt_recorded_cannot_add_markup(story):
    markup = "<img src=x>"
    story.run(building=[say("ask_owner", markup, [markup])])
    story.answer(approved=True, reason=markup)
    write_status_page(story.runner, story.config.status_page)

    page = story.config.status_page.read_text()
    assert "<img" not in page
    opened = page.split("Attempt 1: Asked you", 1)[1].split("</details>", 1)[0]
    assert opened.count("&lt;img src=x&gt;") == 3


def test_an_explanation_cannot_add_markup(story):
    story.run(building=[WRITE_CODE | say("passed", "<img src=x>")])
    write_status_page(story.runner, story.config.status_page)

    page = story.config.status_page.read_text()
    assert "<img" not in page
    assert "The lead's explanation:</b> &lt;img src=x&gt;" in page


def test_an_approved_breakdown_cannot_add_markup(factory):
    """The simple words or a choice reach an opened story without being escaped."""
    markup = "<img src=x>"
    body = dict.fromkeys(("outcome", "explanation", "why_now"), markup)
    body |= dict.fromkeys(("before", "after"), markup) | {"demoable": True}
    body |= dict.fromkeys(("worked_when", "unsure_about", "criteria"), [markup])
    body["choices"] = [dict.fromkeys(CHOICE_FIELDS, markup)]
    draft = Draft("story", "Add", body, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    ledger.approve_proposal(factory.owner, proposal_id, factory.person_id)

    assert "In simple words" in read_page(factory)
    assert "<img" not in factory.config.status_page.read_text()


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [
        (0.2, "0 s"),
        (59.7, "1 min 0 s"),
        (185, "3 min 5 s"),
        (3599.8, "1 h 0 min"),
        (90000, "25 h 0 min"),
    ],
)
def test_a_duration_is_shown_in_its_largest_units(seconds, shown):
    assert _show_duration(timedelta(seconds=seconds)) == shown


def test_goals_and_efforts_are_labeled(factory):
    """The owner can't tell a goal from an effort."""
    for kind, name in (("goal", "Harbor"), ("epic", "Lantern")):
        draft = Draft(kind, name, {"text": "Why"}, "Needed")
        proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
        ledger.approve_proposal(factory.owner, proposal_id, factory.person_id)

    work = read_section(factory, "What we are building and why", "Waiting on you")
    assert "Goal Harbor" in work
    assert "Effort Lantern" in work


def test_a_first_sentence_is_not_cut_at_an_abbreviation():
    """The outcome of an old story stops at "e.g."."""
    after = "Each step, e.g. the build, has a row. I can open it."
    assert _find_outcome({"after": after}) == "Each step, e.g. the build, has a row."


def test_costs_separate_progress_from_waste(owner, person_id, factory):
    workstream_id = ledger.register_entity(owner, "workstream", "Product")
    body = {"criteria": ["Adds"], "demoable": False, "before": "No", "after": "Yes"}
    draft = Draft("story", "Add", body, "Needed", part_of_id=workstream_id)
    proposal_id = ledger.propose_as_person(owner, person_id, draft)
    ledger.decide(owner, f"p{proposal_id}", person_id, True)
    factory.change_agent("reviewer", billing="token_billed")
    passed = {"verdict": "passed", "reason": "Fine", "problems": []}

    def spend(name, amount, answer=passed):
        usage = {"input_tokens": 10, name: amount}
        return {"say": [{"usage": usage}, {"answer": answer}]}

    estimate = "estimated_cost_usd"
    wrong = {"write": {"calculator.py": "def add(a, b):\n    return 0\n"}}
    factory.run(
        architecture_check=[
            {"say": [{"usage": {estimate: 0.01}}, "nonsense"]},
            spend(estimate, 0.02),
        ],
        building=[wrong | spend(estimate, 0.04), WRITE_CODE | spend(estimate, 0.08)],
        reviewing=[spend("charged_cost_usd", 0.16)],
    )

    [row] = read_status(factory.runner).workstream_costs
    assert row["name"] == "Product"
    assert row["subscription_usd"] == Decimal("0.15")
    assert row["charged_usd"] == Decimal("0.16")
    assert row["lost"] == Decimal("0.01")
    # The second build and the review after it both belong to the fix round.
    assert row["fix_rounds"] == Decimal("0.24")
    assert row["merged"] == Decimal("0.06")


@pytest.mark.parametrize(
    ("item", "approved", "reason", "problem"),
    [
        ("x1", True, None, "not an item"),
        ("p1; drop", True, None, "not an item"),
        ("p999", True, None, "does not exist"),
        ("j999", True, None, "not waiting"),
        ("e999", True, None, "no test waiting"),
        ("p1", False, None, "needs a reason"),
    ],
)
def test_a_decision_that_makes_no_sense_is_refused(
    owner, person_id, item, approved, reason, problem
):
    with pytest.raises(psycopg.errors.RaiseException, match=problem):
        ledger.decide(owner, item, person_id, approved, reason)


def test_a_no_to_a_final_yes_is_answered_without_asking_for_a_reason(
    factory, logins, test_ledger
):
    """The command asks for a reason before it says that the card takes no no."""
    with psycopg.connect(test_ledger.admin_address) as admin:
        [card_id] = admin.execute(
            "insert into factory.final_question (row_number, version) "
            "values (1, '4c1e9ab2d0') returning id"
        ).fetchone()

    result = run_command(factory, logins, "decline", f"r{card_id}")

    assert result.returncode != 0
    assert result.stderr.strip() == (
        "This card takes only a yes. Don't approve it, and the row stays open."
    )


@pytest.mark.usefixtures("story_id")
def test_the_owner_can_approve_and_look_from_the_command_line(factory, logins):
    def run(*arguments):
        return run_command(factory, logins, *arguments)

    factory.write_script()
    assert run("run").returncode == 0
    item = f"j{factory.list_jobs()[-1]['id']}"
    assert run("approve", item).stdout == f"Approved {item}\n"
    assert "not waiting" in run("approve", item).stderr
    assert run("run").returncode == 0
    assert run("status").returncode == 0
    assert read_status(factory.runner).changes == []

    assert (factory.repository / "calculator.py").read_text() == ADD
