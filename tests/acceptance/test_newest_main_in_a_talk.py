"""Each message to the planner comes with the newest main, or doesn't reach it."""

import subprocess

import pytest
from blocked_repository import replace_main
from interruptions import wait_until
from moving_main import Connection, Talk, start_command
from project_repositories import FactoryWithAddress, GardenWithAddress, publish
from second_project import FILES
from test_incomplete_repository import (
    GONE,
    NO_STANDARDS,
    NOT_REACHED,
    with_changes,
    word,
)
from test_planning_in_one_project import describe_story, reply

# Both from the story, word for word.
ABOUT = (
    "The code in your folder changed since your last turn. These files are different "
    "now. Read them again before you rely on them."
)
NOT_GIVEN = "The planner didn't get your message. Send it again when this is solved."


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def read_tasks(place):
    return [entry["task"] for entry in place.list_tasks("planning")]


def check_changed(task, *expected):
    """Check that the task names exactly these files, in whatever order."""
    changed = task.get("changed_files")
    assert changed is not None, "The planner isn't told that the code changed"
    assert changed.keys() == {"about", "files"}
    assert changed["about"] == ABOUT
    # The story leaves open if a deleted file is marked, as in other tasks.
    names = [name.removesuffix(" (deleted)") for name in changed["files"]]
    assert sorted(names) == sorted(expected)


def say_in_vain(place, talk, message):
    """Send a message that may start no agent, and return what is shown."""
    log = place.folder / "tasks.jsonl"
    before = log.read_text() if log.exists() else ""
    shown = " ".join(talk.say(message).split())
    after = log.read_text() if log.exists() else ""
    assert after == before, "An agent was started"
    return shown


def test_each_message_comes_with_the_newest_main(garden):
    """The planner answers from old code, or isn't told which files it must reread."""
    garden.write_script(
        planning=[
            {"shell": "cat docs/garden.md >> ../read"} | reply(),
            reply(),
            # An agent that fails would end the talk, and hide what is wrong.
            {"shell": "cat docs/moved.md docs/größe.md >> ../read || true"} | reply(),
            reply(),
        ]
    )
    with Talk(garden, "Garden") as talk:
        publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})
        talk.say("One")
        talk.say("Two")
        publish(garden.server, "Standards", {"STANDARDS.md": "# Stricter\n"})
        # This brings the change to the work folder before the talk fetches it.
        garden.start_well()
        changes = {
            "STANDARDS.md": "# Stricter\n",
            "docs/garden.md": GONE,
            "docs/moved.md": "# Newer\n",
            "docs/größe.md": "# Size\n",
        }
        replace_main(garden.server, with_changes(changes))
        talk.say("Three")
        talk.say("Four")
        assert talk.finish() == 0

    first, second, third, fourth = read_tasks(garden)
    assert (garden.folder / "read").read_text() == "# Newer\n# Newer\n# Size\n"
    check_changed(third, *changes)
    # The first turn has none before it.
    for task in (first, second, fourth):
        assert "changed_files" not in task, task["message"]


@pytest.mark.parametrize(
    ("problem", "words"), [("cut off", NOT_REACHED), ("incomplete", NO_STANDARDS)]
)
def test_a_message_without_a_good_fetch_does_not_reach_the_planner(
    garden, problem, words
):
    """The planner works from old code, or the talk ends or forgets something."""
    connection = Connection(garden)
    garden.write_script(planning=[reply(describe_story("Next")), reply()])
    refusal = f"{word(words)[0]} {NOT_GIVEN}"
    files = FILES | {"docs/solved.md": "Solved\n"}

    def break_repo():
        if problem == "cut off":
            connection.cut()
        else:
            replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))

    with Talk(garden, "Garden", **connection.variables) as talk:
        break_repo()
        assert say_in_vain(garden, talk, "Lost at first") == refusal
        connection.repair()
        replace_main(garden.server, files)
        assert 'is waiting for your approval: story "Next"' in talk.say("One")
        break_repo()
        assert say_in_vain(garden, talk, "Lost later") == refusal
        connection.repair()
        replace_main(garden.server, files | {"docs/garden.md": "# Newer\n"})
        talk.say("Two")
        assert talk.finish() == 0

    first, second = read_tasks(garden)
    assert first["message"] == "One"
    assert first["workstream"] == "Garden"
    assert second["message"] == "Two"
    assert second["session"] == "session-1"
    assert 'story "Next"' in second["proposal_results"][0]
    check_changed(second, "docs/garden.md")
    assert [run["outcome"] for run in garden.list_runs()] == ["succeeded"]


def test_a_talk_without_an_address_stays_as_it_was(near):
    """Without the setting, a message is refused, or the code changes under a talk."""
    near.write_script(
        planning=[{"shell": "cat docs/garden.md >> ../read"} | reply()] * 4
    )
    good = near.address
    for address in (None, good):
        near.address = address
        with Talk(near, "Main work") as talk:
            talk.say("One")
            publish(near.server, "Newer", {"docs/garden.md": f"# For {address}\n"})
            talk.say("Two")

    _, without_address, _, with_address = read_tasks(near)
    assert "changed_files" not in without_address
    check_changed(with_address, "docs/garden.md")
    assert (near.folder / "read").read_text().splitlines() == [
        "# Garden",
        "# Garden",
        "# For None",
        f"# For {good}",
    ]


@pytest.mark.parametrize("second", [["plan", "Garden"], ["run"]], ids=lambda c: c[0])
def test_two_commands_that_fetch_at_once_both_succeed(garden, second):
    """One of them stops at the other's lock, or removes it and breaks the other."""
    # Git calls this program in the middle of its work in the work folder.
    slow = garden.folder / "slow.sh"
    slow.write_text(
        f"touch '{garden.folder}/reached'\n"
        f"while [ ! -e '{garden.folder}/released' ]; do sleep 0.05; done\ncat\n"
    )
    settings = garden.folder / "slow_settings"
    settings.write_text(f'[filter "slow"]\n\tsmudge = "sh \'{slow}\'"\n')
    garden.write_script(planning=[reply(), reply()])
    # The ledger itself makes others wait while a repo is remembered for the first time.
    garden.start_well()
    files = {
        ".gitattributes": "docs/garden.md filter=slow\n",
        "docs/garden.md": "New\n",
    }
    publish(garden.server, "Slow", files)
    commands = [["plan", "Garden"], second]
    started = []
    try:
        for command in commands:
            variables = {"GIT_CONFIG_GLOBAL": str(settings)}
            started.append(start_command(garden, *command, **variables))
            wait_until((garden.folder / "reached").exists)
        # Enough to come to the fetch. It may end here only because it failed.
        try:
            started[1].wait(8)
        except subprocess.TimeoutExpired:
            pass
        (garden.folder / "released").touch()
        shown = [process.communicate("Hello\n", timeout=60)[0] for process in started]
    finally:
        for process in started:
            process.kill()

    assert [process.returncode for process in started] == [0, 0], shown
    # A message can also be refused without an error at the end.
    assert len(read_tasks(garden)) == commands.count(["plan", "Garden"]), shown
