"""`factory check-work` says in one line whether a start would find work.

The owner's commands run in a container that has the ledger but not the project,
so these tests take the project away before they ask.
"""

from dataclasses import replace

import pytest
from project import run_command
from test_story_path import add_story, bring_into_state, finish_job, move_to

from factory import ledger

TABLES = ("job", "job_event", "run", "verdict", "drift_flag", "view_mark")


def check_work(factory, logins):
    nowhere = factory.folder / "nowhere"
    object.__setattr__(factory.config, "repository", nowhere)
    object.__setattr__(factory.config, "worktrees", nowhere)
    return run_command(factory, logins, "check-work")


def read_answer(factory, logins):
    result = check_work(factory, logins)
    assert result.returncode == 0, result.stderr
    return result.stdout


def read_ledger(factory):
    return {name: factory.read(f"select * from factory.{name}") for name in TABLES}


@pytest.mark.parametrize("state", ["queued", "running"])
def test_queued_and_interrupted_steps_are_work(factory, logins, state):
    """An interrupted step is not seen as work, or looking changes something."""
    add_story(factory)
    move_to(factory, "building")
    # A step that is running while no factory is at work was interrupted.
    bring_into_state(factory, "building", state)
    before = read_ledger(factory)

    assert read_answer(factory, logins) == "Work: Build of Add numbers\n"
    assert read_ledger(factory) == before
    assert not factory.config.status_page.exists()


def test_only_one_line_is_printed_for_several_stories(factory, logins):
    """Each queued story gets a line of its own."""
    add_story(factory, "First")
    add_story(factory, "Second")

    answer = read_answer(factory, logins)
    assert answer == "Work: Check against decisions of First\n"


def test_what_waits_for_the_owner_is_no_work(factory, logins):
    """A question, a blocked or a held back story starts the factory."""
    add_story(factory, "Finished")
    move_to(factory, "architecture_record")
    finish_job(factory, "passed")
    for state in ("waiting on you", "blocked"):
        add_story(factory, f"Story {state}")
        bring_into_state(factory, "architecture_check", state)
    story_id = add_story(factory, "Held back")
    mismatch = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])

    assert read_answer(factory, logins) == "No work.\n"


def test_a_factory_at_work_is_reported(factory, logins):
    """The step of a running factory is taken for an interrupted one."""
    add_story(factory)
    bring_into_state(factory, "architecture_check", "running")
    ledger.hold_runner_name(factory.runner, factory.config.runner_name)

    assert read_answer(factory, logins) == "Already running.\n"


def test_an_unreachable_ledger_is_an_error(factory, logins):
    """No answer from the ledger is taken for no work."""
    assert read_answer(factory, logins) == "No work.\n"

    unreachable = "postgresql://nobody@127.0.0.1:1/nothing"
    broken = replace(logins, owner=unreachable, runner=unreachable)
    result = check_work(factory, broken)
    assert result.returncode != 0
    assert result.stdout == ""
