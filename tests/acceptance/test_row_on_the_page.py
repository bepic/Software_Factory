"""The status page shows each story's place in its row, and what the row waits for."""

import pytest
from claude_limits import HOUR, find_reset, show_time
from shown_page import ShownPage
from story_rows import (
    RUNNER_IS_OFF,
    find_heading,
    find_story,
    finish_story,
    flag_mismatch,
    hold,
    read_entry,
    read_heading,
    read_home,
    start_row,
)
from test_story_path import add_story, finish_job, move_to

from factory import ledger
from factory.ledger import ClaudeLimit

# The names are those of the example in the story.
NAMES = (
    "Home starts with what waits",
    "What changed, one entry per story",
    "What is coming next",
)
NEXT_STARTS = "The next story in the row then starts without it."
NOTHING_CAN_START = "No queued story can start, so nothing starts by itself."


def start_agent(factory, name, agent):
    """Start the next step of a story with this agent. Returns the job and the run."""
    job_id = ledger.claim_job(factory.runner, factory.config.runner_name)
    [job] = factory.read(f"select * from factory.job where id = {job_id}")
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.owner, "agent", agent),
        subject_id=find_story(factory, name),
        stage=job["stage"],
        tool="stand-in",
        model="none",
        billing="subscription",
        job_id=job_id,
    )
    return job, run_id


def test_running_and_queued_stories_show_their_place(factory, logins):
    """The place is missing or wrong, or a story outside the row gets one."""
    start_row(factory, logins, *NAMES)
    # The command itself has already written the page.
    page = ShownPage(factory.config.status_page.read_text())
    assert find_heading(page, NAMES[0]).read_text() == (
        f"Story {NAMES[0]} · queued, story 1 of 3 in a row"
    )

    move_to(factory, "building")
    job, _ = start_agent(factory, NAMES[0], "lead")
    add_story(factory, "Outside")

    since = show_time(job["claimed_at"])
    assert [read_heading(factory, name) for name in (*NAMES, "Outside")] == [
        f"Story {NAMES[0]} · by the lead, since {since}, story 1 of 3 in a row",
        f"Story {NAMES[1]} · queued, story 2 of 3 in a row",
        f"Story {NAMES[2]} · queued, story 3 of 3 in a row",
        "Story Outside · queued",
    ]


@pytest.mark.parametrize("how", ["waiting_on_owner", "blocked", "mismatch"])
def test_a_stopped_story_keeps_its_place(factory, logins, how):
    """A stopped story shows no place, or a finished one no longer counts."""
    start_row(factory, logins, *NAMES)
    finish_story(factory)
    hold(factory, NAMES[1], how)

    assert read_heading(factory, NAMES[1]).endswith(", story 2 of 3 in a row")
    assert read_heading(factory, NAMES[2]).endswith("· queued, story 3 of 3 in a row")


@pytest.mark.parametrize("how", ["waiting_on_owner", "blocked", "mismatch"])
def test_the_reminder_to_start_is_left_out_when_nothing_can_start(factory, logins, how):
    """The owner is told to start the factory, which would then do nothing."""
    start_row(factory, logins, "First", "Second")
    assert RUNNER_IS_OFF in read_home(factory)

    hold(factory, "First", how)
    assert RUNNER_IS_OFF not in read_home(factory)

    add_story(factory, "Outside")
    assert RUNNER_IS_OFF in read_home(factory)


@pytest.mark.parametrize("state", ["waiting_on_owner", "blocked"])
def test_declining_says_that_the_next_story_starts(factory, logins, state):
    """The owner fears that ending one story ends the whole row."""
    start_row(factory, logins, "First", "Second")
    finish_job(factory, state, stage_if_approved="building")

    entry = read_entry(factory, "First")
    assert f'"reason" Declining ends the story. {NEXT_STARTS}' in entry


@pytest.mark.parametrize("name", ["First", "Second", "Outside"])
def test_declining_promises_no_next_story_where_none_follows(factory, logins, name):
    """The last story, a merged one or one outside the row promises a next start."""
    if name == "Outside":
        add_story(factory, "Outside")
    start_row(factory, logins, "First", "Second")
    if name == "First":
        # Its last step comes after the merge.
        move_to(factory, "architecture_record")
    if name == "Second":
        finish_story(factory)
    finish_job(factory, "waiting_on_owner", stage_if_approved="building")

    entry = read_entry(factory, name)
    assert "Declining ends the story." in entry
    assert NEXT_STARTS not in entry


def test_declining_a_demo_does_not_start_the_next_story(factory, logins):
    """The page says that the next story starts, but this one goes back to the lead."""
    start_row(factory, logins, "First", "Second")
    move_to(factory, "demo")
    finish_job(
        factory,
        "waiting_on_owner",
        stage_if_approved="merging",
        stage_if_declined="building",
    )

    entry = read_entry(factory, "First")
    assert "Declining sends it back to the lead." in entry
    assert NEXT_STARTS not in entry


@pytest.mark.parametrize("has_reset", [True, False], ids=["reset", "no reset"])
def test_a_wait_does_not_promise_work_that_cannot_start(factory, logins, has_reset):
    """The page says that the work goes on after a limit, but the row is held."""
    start_row(factory, logins, "First", "Second")
    _, run_id = start_agent(factory, "First", "architect")
    reset = find_reset(3 * HOUR) if has_reset else None
    limit = ClaudeLimit("five_hour", reset)
    ledger.wait_for_limit(factory.runner, run_id, "Limit reached", limit)
    line = f"It resets {show_time(reset)}." if reset else "Claude gave no reset time."
    usual = "Then the work goes on by itself." if reset else "The next try is after "
    assert f"{line} {usual}" in read_home(factory)

    flag_mismatch(factory, "First")

    home = read_home(factory)
    assert f"Waiting for your 5 hour Claude limit {line} {NOTHING_CAN_START}" in home
    assert usual not in home
