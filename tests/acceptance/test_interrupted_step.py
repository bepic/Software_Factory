"""A step that was stopped goes on with the files its agent was allowed to change.

The factory runs as its own process and is really stopped. The stand-in agents
follow a script: the first entry for a stage is its first run, and so on.
"""

import os
import signal
from pathlib import Path

import pytest
from interruptions import (
    COPY_FILES,
    STILL_BUSY,
    WAIT,
    list_continued,
    read_task,
    run_to_the_end,
    stop_before_the_result,
    stop_during,
)
from project import ADD, NEW_TEST, WRITE_CODE, run_command
from test_story_path import read_page

from factory.workspace import run_git

GIVE_UP = (
    "This step was interrupted 4 times. Approve to start it again without the "
    "unfinished files, or decline to end the story."
)
COMMIT = "git add --all && git -c user.name=a -c user.email=a@b commit -qm mine"
MERGED = ("architecture_record", 0, "passed")
HELPER = {"write": {"helper.py": "half = 1\n"}}
JUNK = {"write": {"junk.py": "junk = 1\n"}}
OVERSPENT = [{"usage": {"input_tokens": 9, "estimated_cost_usd": 1.5}}]


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
def test_a_stopped_build_goes_on_with_its_files(story, logins, how):
    """The files of a stopped step are thrown away, or their deletions undone."""
    half_done = {
        "write": {"calculator.py": ADD, "helper.py": "half = 1\n"},
        "shell": "rm tests/test_existing.py",
    }
    story.write_script(building=[half_done | STILL_BUSY, COPY_FILES])

    stop_during(story, logins, "building", how)
    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    task = read_task(story, "building", 1)
    assert "calculator.py" in task
    assert "helper.py" in task
    assert not (story.folder / "seen/tests/test_existing.py").exists()
    assert story.list_stages()[2] == ("building", 0, "passed")
    assert story.list_stages()[-1] == MERGED
    assert run_git(story.repository, "show", "main:calculator.py") == ADD
    assert "helper.py" in run_git(story.repository, "ls-tree", "-r", "main")


def test_the_architect_and_the_reviewer_start_again(story, logins):
    """An agent that only reads is given files that an earlier run left."""
    story.write_script(
        architecture_check=[JUNK | STILL_BUSY],
        building=[WRITE_CODE | STILL_BUSY],
        reviewing=[JUNK | STILL_BUSY, COPY_FILES],
    )

    for stage in ("architecture_check", "building", "reviewing"):
        stop_during(story, logins, stage)
    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    assert not (story.folder / "seen/junk.py").exists()
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize("then", ["true", COMMIT], ids=["uncommitted", "committed"])
def test_a_forbidden_change_is_not_kept(story, logins, then):
    """A changed locked test survives the stop, for example through a commit."""
    cheat = {
        "write": {
            "helper.py": "half = 1\n",
            "tests/acceptance/test_add.py": "",
            "tests/conftest.py": "",
        },
        "shell": f"rm pytest.ini; {then}",
    }
    story.write_script(building=[cheat | STILL_BUSY, WRITE_CODE | COPY_FILES])

    stop_during(story, logins, "building")
    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    task = read_task(story, "building", 1)
    assert "helper.py" in task
    assert "conftest.py" not in task
    seen = story.folder / "seen"
    assert (seen / "helper.py").read_text() == "half = 1\n"
    assert (seen / "tests/acceptance/test_add.py").read_text() == NEW_TEST
    assert (seen / "pytest.ini").exists()
    assert not (seen / "tests/conftest.py").exists()
    assert story.list_stages()[2] == ("building", 0, "passed")


def test_a_link_does_not_bring_outside_content_in(story, logins):
    """Keeping files follows a link and copies what is outside the project."""
    plan = story.repository / "data/plan.txt"
    plan.parent.mkdir()
    plan.write_text("inside\n")
    run_git(story.repository, "add", "--all")
    run_git(story.repository, "commit", "--quiet", "--message", "Plan")
    outside = story.folder / "outside"
    outside.mkdir()
    (outside / "plan.txt").write_text("outside secret\n")
    link = f"ln -s {outside}/plan.txt link.txt; rm -r data; ln -s {outside} data"
    story.write_script(
        building=[HELPER | {"shell": link} | STILL_BUSY, WRITE_CODE | COPY_FILES]
    )

    stop_during(story, logins, "building")
    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    # This walk doesn't enter folders that are links.
    files = [
        Path(folder, name)
        for folder, _, names in os.walk(story.folder / "seen")
        for name in names
    ]
    assert story.folder / "seen/helper.py" in files
    copied = [file for file in files if not file.is_symlink()]
    assert [file for file in copied if b"outside secret" in file.read_bytes()] == []


@pytest.mark.parametrize(
    ("second_run", "stop"),
    [
        ({"shell": "git checkout -q -b elsewhere"} | STILL_BUSY, "while busy"),
        ({"say": []}, None),
        ({"say": [], "sleep": 60}, None),
        ({"say": OVERSPENT, "sleep": 60}, None),
        ({"say": OVERSPENT, "sleep": 60, "shell": WAIT}, "before the result"),
        ({"write": {"pytest.ini": ""}}, None),
        ({"write": {"pytest.ini": ""}, "shell": WAIT}, "before the result"),
    ],
    ids=[
        "left the branch",
        "unusable answer",
        "time limit",
        "cost limit",
        "cost limit, then stopped",
        "forbidden change",
        "forbidden change, then stopped",
    ],
)
def test_nothing_is_kept_after_a_run_that_went_wrong(
    story, logins, test_ledger, second_run, stop
):
    """Files of a rejected run, or those it was given, reach the next agent."""
    story.change_agent("lead", time_limit_seconds=8)
    second_run = second_run | {"write": JUNK["write"] | second_run.get("write", {})}
    story.write_script(
        building=[HELPER | STILL_BUSY, second_run, WRITE_CODE | COPY_FILES]
    )

    stop_during(story, logins, "building")
    if stop == "while busy":
        stop_during(story, logins, "building")
    elif stop == "before the result":
        stop_before_the_result(story, logins, test_ledger.admin_address)
    run_to_the_end(story, logins)

    # Only the second run was given files, so the third started without them.
    assert list_continued(story) == [("building", 1)]
    assert (story.folder / "seen/pytest.ini").read_text() != ""
    assert not (story.folder / "seen/helper.py").exists()
    assert not (story.folder / "seen/junk.py").exists()
    assert story.list_stages()[-1] == MERGED


def test_kept_files_go_through_the_checks(story, logins):
    """Only the new agent's files are checked, so a bad kept file gets through."""
    unused = {"write": {"helper.py": "import os\n"}}
    story.write_script(building=[unused | STILL_BUSY, WRITE_CODE])

    stop_during(story, logins, "building")
    run_to_the_end(story, logins)

    assert story.list_stages()[2] == ("building", 0, "failed")
    task = story.list_tasks("building")[2]["task"]
    assert "linter failed" in str(task["verdicts"][-1]["evidence"]["problems"])


def test_a_stopped_test_writer_goes_on_with_its_tests(story, logins):
    """A kept test that fails is taken for a broken project, so the step blocks."""
    half_done = {
        "write": {"tests/acceptance/test_add.py": NEW_TEST, "calculator.py": ADD}
    }
    story.write_script(test_writing=[half_done | STILL_BUSY, COPY_FILES])

    stop_during(story, logins, "test_writing")
    run_to_the_end(story, logins)

    assert list_continued(story) == [("test_writing", 1)]
    task = read_task(story, "test_writing", 1)
    assert "tests/acceptance/test_add.py" in task
    assert "calculator.py" not in task
    assert (story.folder / "seen/calculator.py").read_text() == ""
    assert story.list_stages()[1] == ("test_writing", 0, "passed")
    assert story.list_stages()[-1] == MERGED


def test_a_kept_test_that_already_passes_is_refused(story, logins):
    """A kept test counts as an existing one, so it needn't fail before the build."""
    files = {
        "tests/acceptance/test_add.py": NEW_TEST,
        "tests/acceptance/test_loose.py": "def test_loose():\n    assert True\n",
    }
    story.write_script(test_writing=[{"write": files} | STILL_BUSY, {}])

    stop_during(story, logins, "test_writing")
    run_to_the_end(story, logins)

    assert story.list_stages()[1] == ("test_writing", 0, "failed")
    task = story.list_tasks("test_writing")[2]["task"]
    problems = str(task["verdicts"][-1]["evidence"]["problems"])
    assert "test_loose is passed before the build" in problems


def interrupt_four_times(story, logins):
    """Stop the first fix round of a build four times, then start the factory."""
    wrong = {"write": {"calculator.py": "def add(a, b):\n    return 7\n"}}
    halves = [
        {"write": {f"{name}.py": "half = 1\n"}} | STILL_BUSY
        for name in ("one", "two", "three", "four")
    ]
    story.write_script(building=[wrong, *halves, WRITE_CODE | COPY_FILES])
    for _ in halves:
        stop_during(story, logins, "building")
    run_to_the_end(story, logins)


def test_the_fourth_interruption_asks_before_starting_afresh(story, logins):
    """A step that never gets done is started forever, or gives up too early."""
    interrupt_four_times(story, logins)

    assert story.list_stages()[-1] == ("building", 1, "blocked")
    assert len(story.list_tasks("building")) == 5
    continued = [("building", turn) for turn in (2, 3, 4)]
    assert list_continued(story) == continued
    task = read_task(story, "building", 4)
    assert all(f"{name}.py" in task for name in ("one", "two", "three"))
    assert GIVE_UP in read_page(story).read_text()

    story.answer(approved=True)
    run_to_the_end(story, logins)

    assert story.list_stages()[4] == ("building", 1, "passed")
    assert list_continued(story) == continued
    for name in ("one", "two", "three", "four"):
        assert not (story.folder / f"seen/{name}.py").exists()
    assert story.list_stages()[-1] == MERGED


def test_declining_after_the_fourth_interruption_ends_the_story(story, logins):
    """A declined step is started again."""
    interrupt_four_times(story, logins)
    assert story.list_stages()[-1] == ("building", 1, "blocked")

    story.answer(approved=False)
    run_to_the_end(story, logins)

    assert story.list_stages()[-1] == ("building", 1, "failed")
    assert len(story.list_tasks("building")) == 5


def test_git_locks_of_a_stopped_commit_are_no_obstacle(story, logins):
    """The lock files of a commit that was cut off stop every later start."""
    staged = WRITE_CODE | {"shell": "git add --all"}
    story.write_script(building=[staged | STILL_BUSY, {}])
    stop_during(story, logins, "building")
    name = f"story-{story.list_jobs()[0]['story_id']}"
    # The names git gives its locks while it commits in a worktree.
    for lock in (
        f"worktrees/{name}/index.lock",
        f"worktrees/{name}/HEAD.lock",
        f"refs/heads/{name}.lock",
    ):
        (story.repository / ".git" / lock).touch()

    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    assert story.list_stages()[2] == ("building", 0, "passed")
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize("note", ["", '{"id": 12'], ids=["empty", "cut off"])
def test_a_damaged_note_about_an_agent_is_no_obstacle(story, logins, note):
    """A half-written note about a running agent stops every later start."""
    story.write_script(building=[WRITE_CODE | STILL_BUSY, {}])
    # A stop like this also ends the agent, so none is left running.
    stop_during(story, logins, "building", signal.SIGTERM)
    name = f"story-{story.list_jobs()[0]['story_id']}"
    (story.config.worktrees / f"{name}.agent.json").write_text(note)

    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 1)]
    assert story.list_stages()[-1] == MERGED


def test_an_unfinished_commit_is_no_mismatch(story, logins, test_ledger):
    """The factory's own commit in a stopped step is reported, or its files lost."""
    story.write_script(building=[WRITE_CODE | {"shell": WAIT}, {}])
    stop_before_the_result(story, logins, test_ledger.admin_address)
    # The next start crashes early, because it can't write the page inside a file.
    page = story.config.status_page
    unusable = story.repository / "calculator.py" / "status.html"
    object.__setattr__(story.config, "status_page", unusable)
    assert run_command(story, logins, "run").returncode != 0
    object.__setattr__(story.config, "status_page", page)

    run_to_the_end(story, logins)

    assert story.read("select detail from factory.drift_flag") == []
    assert list_continued(story) == [("building", 1)]
    assert story.list_stages()[2] == ("building", 0, "passed")
    assert story.list_stages()[-1] == MERGED
