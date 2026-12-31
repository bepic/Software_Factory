"""A story in a row starts only when the one before it has finished or ended."""

import pytest
from claude_limits import (
    ANSWER,
    HOUR,
    ask_for_work,
    find_reset,
    stop_at_limit,
    use_claude,
)
from interruptions import STILL_BUSY, run_to_the_end, stop_during
from project import ADD, NEW_TEST, WRITE_CODE, WRITE_TEST
from story_rows import (
    approve_row,
    claim_next,
    describe,
    find_story,
    finish_story,
    flag_mismatch,
    hold,
    propose,
    start_row,
)
from test_story_path import STEPS, add_story, finish_job, move_to

from factory import ledger
from factory.ledger import NextJob, Result
from factory.workspace import contains_commit

FIRST_STEP = "architecture_check"
MULTIPLY = "def multiply(first, second):\n    return first * second\n"
MULTIPLY_TEST = (
    NEW_TEST.replace("test_adds", "test_multiplies")
    .replace("add", "multiply")
    .replace("== 3", "== 2")
)
WRITE_SECOND_TEST = {"write": {"tests/acceptance/test_multiply.py": MULTIPLY_TEST}}
WRITE_SECOND_CODE = {"write": {"calculator.py": f"{ADD}\n\n{MULTIPLY}"}}
TWO_TESTS = [WRITE_TEST, WRITE_SECOND_TEST]
ALL_PASSED = [(stage, "passed") for stage in STEPS]


def list_claims(factory):
    """List the story of each step, in the order in which the steps were started."""
    rows = factory.read(
        "select story.name from factory.job_event event "
        "join factory.job on job.id = event.job_id "
        "join factory.entity story on story.id = job.story_id "
        "where event.to_state = 'claimed' order by event.id"
    )
    return [row["name"] for row in rows]


def list_story_jobs(factory, name):
    story_id = find_story(factory, name)
    return [job for job in factory.list_jobs() if job["story_id"] == story_id]


def list_story_stages(factory, name):
    return [(job["stage"], job["state"]) for job in list_story_jobs(factory, name)]


def find_commit_of(factory, name, stage):
    """Return the commit that a story had after this stage."""
    [job] = [job for job in list_story_jobs(factory, name) if job["stage"] == stage]
    return job["commit_sha"]


def test_all_seven_steps_come_before_the_next_story(factory, logins):
    """The steps of two stories are mixed, or the next starts right after the merge."""
    items = [propose(factory, name) for name in ("Third", "Second", "First")]
    approve_row(factory, logins, *reversed(items))

    for name in ("First", "Second", "Third"):
        for stage, following in zip(STEPS, [*list(STEPS)[1:], None], strict=True):
            assert claim_next(factory) == (name, stage)
            assert claim_next(factory) is None, "Another story started meanwhile"
            [job] = factory.read("select id from factory.job where state = 'claimed'")
            next_job = NextJob(following, 0) if following else None
            result = Result("passed", "Because", next_job=next_job)
            ledger.record_result(factory.runner, job["id"], result, run_id=None)
    assert claim_next(factory) is None


@pytest.mark.parametrize("how", ["waiting_on_owner", "blocked", "mismatch"])
def test_a_stopped_story_holds_back_only_its_row(factory, logins, how):
    """The row goes on past a stopped story, or a story outside the row waits too."""
    start_row(factory, logins, "First", "Second", "Third")
    move_to(factory, "building")
    hold(factory, "First", how)

    assert ask_for_work(factory, logins) == "No work.\n"
    assert claim_next(factory) is None

    add_story(factory, "Outside")
    work = "Work: Check against decisions of Outside\n"
    assert ask_for_work(factory, logins) == work
    assert claim_next(factory) == ("Outside", FIRST_STEP)


def test_a_story_outside_the_row_does_not_hold_it_back(factory, logins):
    """A row waits for a stopped story that isn't part of it."""
    add_story(factory, "Outside")
    start_row(factory, logins, "First", "Second")
    hold(factory, "Outside", "waiting_on_owner")

    assert claim_next(factory) == ("First", FIRST_STEP)


def test_a_finished_story_that_does_not_match_git_holds_the_row(factory, logins):
    """The next story starts although main may lack the one before it."""
    start_row(factory, logins, "First", "Second")
    finish_story(factory)
    flag_mismatch(factory, "First")
    assert ask_for_work(factory, logins) == "No work.\n"
    assert claim_next(factory) is None

    ledger.record_drift(factory.runner, [])
    work = "Work: Check against decisions of Second\n"
    assert ask_for_work(factory, logins) == work
    assert claim_next(factory) == ("Second", FIRST_STEP)


@pytest.mark.parametrize(
    ("approved", "if_declined", "expected"),
    [
        (True, "building", ("First", "merging")),
        (False, "building", ("First", "building")),
        (False, None, ("Second", FIRST_STEP)),
    ],
    ids=["approved", "sent back", "ended"],
)
def test_the_owners_answer_decides_which_story_goes_on(
    factory, logins, approved, if_declined, expected
):
    """An ended story stops the row, or the next overtakes one that isn't finished."""
    start_row(factory, logins, "First", "Second")
    move_to(factory, "demo")
    finish_job(
        factory,
        "waiting_on_owner",
        stage_if_approved="merging",
        stage_if_declined=if_declined,
    )
    factory.answer(approved)

    assert claim_next(factory) == expected


def test_the_second_story_is_built_on_the_first(factory, logins):
    """The second starts from an old main, or the row skips a demo or adds one."""
    items = [
        propose(factory, "First", body=describe(demoable=True)),
        propose(factory, "Second", body=describe(demoable=False)),
    ]
    approve_row(factory, logins, *items)
    factory.write_script(
        test_writing=TWO_TESTS, building=[WRITE_CODE, WRITE_SECOND_CODE]
    )

    run_to_the_end(factory, logins)
    assert list_story_stages(factory, "First")[-1] == ("demo", "waiting_on_owner")
    assert list_story_stages(factory, "Second") == [(FIRST_STEP, "queued")]
    factory.answer(approved=True)
    run_to_the_end(factory, logins)

    # The second has nothing to see, so it merges without a question.
    assert list_story_stages(factory, "First") == ALL_PASSED
    assert list_story_stages(factory, "Second") == ALL_PASSED
    built = find_commit_of(factory, "First", "building")
    started_from = find_commit_of(factory, "Second", FIRST_STEP)
    assert contains_commit(factory.repository, started_from, built)


@pytest.mark.parametrize("stop", ["killed", "Claude limit"])
def test_the_order_survives_a_stop(factory, logins, monkeypatch, stop):
    """After a stop, the second story overtakes the interrupted step of the first."""
    start_row(factory, logins, "First", "Second", demoable=False)
    work = [WRITE_CODE, WRITE_SECOND_CODE]
    if stop == "killed":
        factory.write_script(test_writing=TWO_TESTS, building=[STILL_BUSY, *work])
        stop_during(factory, logins, "building")
        assert ask_for_work(factory, logins) == "Work: Build of First\n"
    else:
        use_claude(factory, monkeypatch, "lead")
        limited = stop_at_limit(resetsAt=find_reset(3 * HOUR))
        answered = [turn | {"say": [ANSWER]} for turn in work]
        factory.write_script(test_writing=TWO_TESTS, building=[limited, *answered])
        run_to_the_end(factory, logins)
    assert list_claims(factory) == ["First"] * 3

    run_to_the_end(factory, logins)

    # The interrupted step was started twice.
    assert list_claims(factory) == ["First"] * 8 + ["Second"] * 7
    assert list_story_stages(factory, "Second") == ALL_PASSED
