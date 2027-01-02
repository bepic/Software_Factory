"""The factory fetches the repo of a project itself, and remembers which one it is."""

import os
import shutil
import time
from unittest.mock import patch

import pytest
from interruptions import STILL_BUSY, list_continued, stop_during
from project import ADD
from project_repositories import (
    SETTING,
    FactoryWithAddress,
    GardenWithAddress,
    copy_server,
    open_clone,
    publish,
    read_files,
    read_main,
    read_remembered,
    serve,
)
from recorded_changes import copy
from second_project import GARDEN_CODE, add_story_to
from test_planning_in_one_project import reply
from test_row_order import ALL_PASSED, list_story_stages

from factory import ledger
from factory.workspace import run_git

CODE = "src/calculator.py"
COMMANDS = (["run"], ["plan", "Garden"], ["check-examples", "Beds"])


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def leave_old_locks(repository):
    """Leave the locks of a git that was stopped ten minutes ago."""
    for name in ("index", "config", "refs/remotes/origin/main"):
        lock = repository / ".git" / f"{name}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.touch()
        long_ago = time.time() - 600
        os.utime(lock, (long_ago, long_ago))


def merge_second_history(server):
    """Merge a history with a later first commit into main. Returns the older one."""
    with open_clone(server) as clone:
        first = run_git(clone, "rev-parse", "HEAD").strip()
        run_git(clone, "checkout", "--quiet", "--orphan", "other")
        later = f"{int(time.time()) + 1000} +0000"
        with patch.dict(os.environ, GIT_COMMITTER_DATE=later, GIT_AUTHOR_DATE=later):
            run_git(clone, "commit", "--quiet", "--message", "Other history")
            run_git(clone, "checkout", "--quiet", "main")
            unrelated = "--allow-unrelated-histories"
            run_git(clone, "merge", "--quiet", "--no-edit", unrelated, "other")
        run_git(clone, "push", "--quiet", "origin", "main")
    return first


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command[0])
def test_a_missing_work_folder_gets_the_newest_main(garden, command):
    """A command doesn't fetch, or needs a work folder that is already there."""
    garden.add_examples("Beds")
    shutil.rmtree(garden.repository)
    publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})

    garden.start_well(*command)

    assert read_files(garden.repository) == read_main(garden.server)


def test_an_old_work_folder_gets_exactly_the_newest_main(garden):
    """A changed, left over or deleted file stays, or a replaced commit stops it."""
    with open_clone(garden.server) as clone:
        first = run_git(clone, "rev-parse", "HEAD").strip()
    publish(garden.server, "Second", {"docs/old.md": "Old\n"})
    garden.start_well()
    publish(garden.server, "Instead", {"docs/new.md": "New\n"}, start=first)
    (garden.repository / "docs/garden.md").write_text("Changed here\n")
    (garden.repository / "docs/stray.md").write_text("Stray\n")

    garden.start_well()

    assert read_files(garden.repository) == read_main(garden.server)


def test_agents_start_from_the_newest_main(factory, garden):
    """The planner or the first step reads code from before the fetch."""
    garden.write_script(
        planning=[{"shell": "cp docs/garden.md ../planner_read"} | reply()],
        architecture_check=[{"shell": "cp docs/garden.md ../../architect_read"}],
        building=[GARDEN_CODE],
    )
    publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})
    garden.start_well("plan", "Garden")
    assert (garden.folder / "planner_read").read_text() == "# Newer\n"

    publish(garden.server, "Newest", {"docs/garden.md": "# Newest\n"})
    add_story_to(factory, "Garden", "Far story")
    garden.start_well()
    assert (garden.folder / "architect_read").read_text() == "# Newest\n"


def test_only_the_runner_can_read_the_download(garden):
    """An agent can read or change a repo while the factory still checks it."""
    run_git(garden.server, "update-server-info")
    temporary = garden.folder / "temporary"
    temporary.mkdir()
    downloads = []

    def is_private(folder):
        inside = [p for p in folder.parents if garden.folder in p.parents]
        return any(p.stat().st_mode & 0o077 == 0 for p in [folder, *inside])

    def answer(path):
        file = garden.server / path.removeprefix("/garden.git/")
        if "/objects/" in path:
            downloads.extend(
                is_private(folder)
                for folder in garden.folder.rglob("objects")
                if garden.repository not in folder.parents
            )
        return (200, file.read_bytes()) if file.is_file() else (404, b"")

    with serve(answer) as address:
        garden.address = f"{address}/garden.git"
        garden.start_well(TMPDIR=str(temporary))

    assert downloads, "Nothing was downloaded to a folder outside the work folder"
    assert all(downloads), "Others can read the folder with the download"


def test_a_new_address_of_the_same_repo_is_used_from_then_on(factory, garden):
    """A repo that moved is refused, or its stories still go to the old place."""
    garden.start_well()
    old = garden.server
    garden.address = copy_server(old, garden.folder / "moved.git")
    add_story_to(factory, "Garden", "Far story")

    garden.start_well()

    assert list_story_stages(factory, "Far story") == ALL_PASSED
    assert read_main(garden.address)[CODE].decode() == ADD
    assert read_main(old)[CODE] == b""
    # The command that opens pull requests finds the repo by this.
    origin = run_git(garden.repository, "remote", "get-url", "origin").strip()
    assert origin == garden.address


def test_a_start_keeps_the_stories_under_way(factory, garden, logins):
    """The fetch loses a branch or unfinished files, or stops at an old lock."""
    garden.write_script(building=[GARDEN_CODE | STILL_BUSY, {}], planning=[reply()])
    add_story_to(factory, "Garden", "Far story")
    with garden.environment():
        stop_during(garden, logins, "building")
    publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})
    leave_old_locks(garden.repository)

    garden.start_well("plan", "Garden")
    assert read_files(garden.repository) == read_main(garden.server)

    leave_old_locks(garden.repository)
    garden.start_well()
    # The second builder wrote nothing, so the code is the one that was unfinished.
    assert list_continued(garden) == [("building", 1)]
    assert list_story_stages(factory, "Far story") == ALL_PASSED
    assert read_main(garden.server)[CODE].decode() == ADD


def test_a_change_of_the_factory_gets_its_name_after_the_fetch(factory, near):
    """The name is looked up in old code, or a refused start uses the change up."""
    for name in ("pyproject.toml", "uv.lock", "src"):
        copy(near.repository / name, near.folder / name)
    good, near.address = near.address, "https://ghp_Secret@github.com/name/repo"
    assert near.command("run").returncode != 0, "The start was not refused"
    assert ledger.list_factory_changes(factory.runner) == []

    settings = (near.folder / "factory.toml").read_text()
    publish(near.server, "New settings", {"factory.toml": settings})
    near.address = good
    near.start_well()

    changes = ledger.list_factory_changes(factory.runner)
    assert [change["name"] for change in changes] == ["New settings"]


def test_the_first_good_start_remembers_the_very_first_commit(garden):
    """The newest commit is remembered, a later history's first one, or several."""
    first = merge_second_history(garden.server)

    garden.start_well()
    remembered = read_remembered(garden.admin_address)
    assert len(remembered) == 1
    assert first in remembered[0].values()

    publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})
    garden.start_well()
    assert read_remembered(garden.admin_address) == remembered


def test_no_agent_and_no_project_command_gets_the_address(factory, garden):
    """The factory's own tests find the address, and would try to use it."""
    seen = garden.folder / "environments"
    for name in ("install", "test", "lint", "check_format"):
        command = getattr(garden.config.commands, name)
        keep = f'echo COMMAND={name} >> {seen}; env >> {seen}; exec "$@"'
        garden.change_command(name, ["sh", "-c", keep, "sh", *command])
    garden.write_script(building=[GARDEN_CODE], planning=[reply()])
    garden.start_well("plan", "Garden")
    add_story_to(factory, "Garden", "Far story")
    garden.start_well()

    lines = seen.read_text().splitlines()
    commands = {line for line in lines if line.startswith("COMMAND=")}
    assert len(commands) == 4, f"Not every command has run: {commands}"
    assert SETTING not in {line.partition("=")[0] for line in lines}
    for stage in ("planning", "architecture_check", "test_writing", "building"):
        [agent] = garden.list_tasks(stage)
        assert SETTING not in agent["environment"], stage
