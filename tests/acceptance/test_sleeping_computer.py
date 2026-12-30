"""A computer that sleeps during a step costs no work and no fix round.

These tests take most of a minute, because only a real pause of more than 30
seconds shows that the factory notices one.
"""

import sys

from interruptions import (
    WAIT,
    count_interruptions,
    list_continued,
    run_with_a_sleep,
)
from project import WRITE_CODE
from test_open_step import read_only_attempt
from test_story_path import STEPS

ALL_PASSED = [(stage, 0, "passed") for stage in STEPS]
# Shorter than the sleep, and much longer than what the tests do while awake.
TIME_LIMIT = 15


def install_after_waiting(story, exit_code):
    """Make the first install wait until the sleep is over, then end like this."""
    program = f"""
import pathlib, sys, time
folder = pathlib.Path({str(story.folder)!r})
if not (folder / "reached").exists():
    (folder / "reached").touch()
    while not (folder / "released").exists():
        time.sleep(0.05)
    time.sleep(2)
    sys.exit({exit_code})
"""
    story.change_command("install", [sys.executable, "-c", program])
    story.change_command("time_limit_seconds", TIME_LIMIT)


def test_an_agent_without_an_answer_after_a_sleep_is_continued(story, logins):
    """A connection that broke in a sleep blocks the story or loses its files."""
    broken = WRITE_CODE | {"shell": WAIT, "say": [], "exit": 1}
    story.write_script(building=[broken, {}])

    run_with_a_sleep(story, logins)

    assert list_continued(story) == [("building", 1)]
    assert story.list_stages() == ALL_PASSED
    attempt = read_only_attempt(story, "building")
    assert "Interrupted once, then continued." in attempt


def test_a_command_that_fails_after_a_sleep_is_tried_again(story, logins):
    """An error that comes from the sleep blocks the story."""
    install_after_waiting(story, exit_code=1)
    story.write_script()

    run_with_a_sleep(story, logins)

    assert story.list_stages() == ALL_PASSED
    assert count_interruptions(story) == 1


def test_a_sleep_does_not_use_up_an_agents_time(story, logins):
    """An agent is killed at its time limit because the computer slept."""
    story.change_agent("lead", time_limit_seconds=TIME_LIMIT)
    story.write_script(building=[WRITE_CODE | {"shell": f"{WAIT}; sleep 2"}])

    run_with_a_sleep(story, logins)

    assert story.list_stages() == ALL_PASSED
    assert len(story.list_tasks("building")) == 1
    assert count_interruptions(story) == 0


def test_a_sleep_does_not_use_up_a_commands_time(story, logins):
    """A command is stopped at its time limit because the computer slept."""
    install_after_waiting(story, exit_code=0)
    story.write_script()

    run_with_a_sleep(story, logins)

    assert story.list_stages() == ALL_PASSED
    assert count_interruptions(story) == 0
