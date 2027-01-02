"""A repo that lacks something is refused before any agent starts, and the page says so.

What the page shows for each of the older problems is checked where they are made, in
test_refused_repository.py.
"""

import re
from contextlib import contextmanager
from datetime import datetime
from socketserver import BaseRequestHandler, ThreadingTCPServer
from threading import Thread

import psycopg
import pytest
from blocked_repository import (
    NEXT_TRY,
    START_AGAIN,
    let_time_pass,
    list_entries,
    read_blocked,
    read_flags,
    read_page,
    replace_main,
    split_words,
)
from claude_limits import ask_for_work, list_times_in_half_an_hour, show_time
from health_card import read_card
from interruptions import STILL_BUSY, list_continued, run_to_the_end, stop_during
from project_repositories import (
    FactoryWithAddress,
    GardenWithAddress,
    read_files,
    serve,
)
from second_project import FILES, GARDEN_CODE, add_story_to, name_project
from shown_page import ShownPage
from test_own_project import stop_at_limit
from test_project_settings import read_ledger
from test_row_order import ALL_PASSED, list_story_stages
from test_story_explains_itself import TIME

from factory import ledger
from factory.status_page import write_status_page
from factory.workspace import run_git

NO_TESTS = (
    "It has no tests. Add at least one test that passes, such as tests/test_start.py."
)
NO_CHECKS = (
    "It has no checks that run on pull requests. Add a file in .github/workflows/ "
    "that runs the tests on pull_request."
)
NOT_IGNORED = (
    "Git would keep Python's temporary files. Add the line __pycache__/ to .gitignore."
)
NO_STANDARDS = "It lacks: STANDARDS.md. Add them to main."
NOT_REACHED = "It can't be reached. Check the internet connection, then start again."
WORKFLOW = ".github/workflows/tests.yml"
GONE = None
# Nothing listens at this port.
UNREACHABLE = "http://127.0.0.1:1/garden.git"
NOT_READY = (
    'Not ready: the repo of "Garden" can\'t be used yet. The status page says why.\n'
)
STRAY = "Branch story-999 belongs to no story"


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def with_changes(changes):
    """Return the files of a complete repo with these changes."""
    files = FILES | changes
    return {path: text for path, text in files.items() if text is not GONE}


def word(*problems, project="Garden"):
    opening = f'The repo of "{project}" can\'t be used yet.'
    return sorted(f"{opening} {problem}" for problem in problems)


def name_work(story):
    return f"Work: Check against decisions of {story}\n"


def refuse(place, command="run", *arguments):
    """Return the problems that a refused start prints. Nothing else may happen."""

    def read_all():
        tables = read_ledger(place.admin_address)
        # The repo is the right one, so a start may already remember it.
        del tables["project_repository"]
        del tables["drift_flag"]
        own, others = read_flags(place)
        tasks = place.folder / "tasks.jsonl"
        return {
            "the ledger": tables,
            "flags of other projects": others,
            "its flags": own,
            "the started agents": tasks.read_text() if tasks.exists() else "",
        }

    before = read_all()
    result = place.command(command, *arguments)
    assert result.returncode != 0, f"It was not refused: {result.stdout}"
    after = read_all()
    if command == "run":
        assert result.returncode == 3, result.stderr
        del before["its flags"]
    for name, content in before.items():
        assert after[name] == content, f"The refused start changed {name}"
    return split_words(result.stderr)


def list_shown(place):
    return [entry.words for entry in list_entries(place)]


@pytest.mark.parametrize(
    ("changes", "problems"),
    [
        (
            dict.fromkeys(FILES, GONE) | {"README.md": "# Garden\n"},
            [
                NO_TESTS,
                NO_CHECKS,
                "It lacks: src/, docs/, STANDARDS.md, pyproject.toml, uv.lock, "
                "ruff.toml, pytest.ini. Add them to main.",
                NOT_IGNORED,
            ],
        ),
        (
            {
                "tests/test_garden.py": GONE,
                "tests/conftest.py": "",
                "tests/testing.py": "",
                "tests/test_plan.md": "",
                "src/test_garden.py": "",
            },
            [NO_TESTS],
        ),
        (
            {WORKFLOW: "# on: pull_request\non: push  # not pull_request\n"},
            [NO_CHECKS],
        ),
        ({WORKFLOW: "on: pull_request_target\n"}, [NO_CHECKS]),
        ({WORKFLOW: GONE, ".github/tests.yml": FILES[WORKFLOW]}, [NO_CHECKS]),
        (
            {
                "docs/garden.md": GONE,
                "docs": "A file, not a folder\n",
                "STANDARDS.md": GONE,
                "src/STANDARDS.md": "# Standards\n",
                "uv.lock": GONE,
            },
            ["It lacks: docs/, STANDARDS.md, uv.lock. Add them to main."],
        ),
        ({".gitignore": "# __pycache__/\n.ruff_cache/\n"}, [NOT_IGNORED]),
        ({".gitignore": "__pycache__/\n!__pycache__/\n"}, [NOT_IGNORED]),
    ],
    ids=[
        "nearly empty",
        "no test",
        "only in a comment",
        "pull_request_target",
        "check in another folder",
        "files in another folder",
        "line in a comment",
        "line taken back",
    ],
)
def test_all_that_is_missing_is_named_at_once(garden, changes, problems):
    """Something missing is not noticed, or only the first problem is told."""
    add_story_to(garden, "Garden", "Far story")
    replace_main(garden.server, with_changes(changes))

    assert refuse(garden) == word(*problems)

    entries = list_entries(garden)
    assert [entry.words for entry in entries] == word(*problems)
    assert {entry.last_line for entry in entries} == {START_AGAIN}


@pytest.mark.parametrize(
    "command",
    [["plan", "Garden"], ["check-examples", "Beds"]],
    ids=lambda command: command[0],
)
def test_other_commands_say_the_same_but_leave_the_page(garden, command):
    """The planner or examiner starts without the files, or the page changes."""
    garden.add_examples("Beds")
    replace_main(
        garden.server, with_changes({WORKFLOW: GONE, "tests/test_garden.py": GONE})
    )
    page = garden.config.status_page
    write_status_page(garden.runner, page)
    before = page.read_text()

    assert refuse(garden, *command) == word(NO_TESTS, NO_CHECKS)
    assert page.read_text() == before


def test_the_factorys_own_repo_is_checked_only_with_an_address(near):
    """Factory's own repo is never checked, or is refused without the new setting."""
    replace_main(near.server, with_changes({"STANDARDS.md": GONE}))
    assert refuse(near) == word(NO_STANDARDS, project="Factory")
    assert list_shown(near) == word(NO_STANDARDS, project="Factory")

    near.address = None
    near.start_well()


def test_each_problem_counts_and_factory_goes_on(factory, garden, logins):
    """Garden's problems stop Factory, vanish at its start or count as one thing."""
    run_git(factory.repository, "branch", "story-999")
    run_to_the_end(factory, logins)
    add_story_to(garden, "Garden", "Far story")
    replace_main(garden.server, with_changes({WORKFLOW: GONE, "STANDARDS.md": GONE}))

    refuse(garden)

    entries = list_entries(garden)
    assert [entry.words for entry in entries] == word(NO_CHECKS, NO_STANDARDS)
    mismatch = rf"Git · doesn't match git, found {TIME}, in Factory {STRAY}"
    assert re.search(mismatch, read_blocked(garden)), "Factory's own mismatch is gone"
    assert "3 things are blocked." in read_page(garden)

    add_story_to(factory, "Factory", "Near story")
    assert ask_for_work(factory, logins) == name_work("Near story")
    factory.write_script()
    run_to_the_end(factory, logins)

    assert list_story_stages(factory, "Near story") == ALL_PASSED
    assert list_entries(garden) == entries
    page = ShownPage(factory.config.status_page.read_text())
    assert re.search(r"\b3 things are blocked now", read_card(page))


def test_a_problem_that_is_found_again_changes_nothing_on_the_page(garden):
    """Each start adds an entry or a line under "Changed", or sets a new time."""
    # Only one, because "Changed" has no fixed order for two with the same time.
    replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))
    refuse(garden)
    let_time_pass(garden, hours=3)
    write_status_page(garden.runner, garden.config.status_page)

    def read_without_its_own_time():
        return re.sub(f"Written {TIME}", "", read_page(garden), count=1)

    before = read_without_its_own_time()
    assert list_shown(garden) == word(NO_STANDARDS)
    refuse(garden)
    assert read_without_its_own_time() == before


def test_only_what_was_added_leaves_the_page(garden):
    """A solved problem stays, an open one goes, or another way to solve it fails."""
    add_story_to(garden, "Garden", "Far story")
    changes = {"tests/test_garden.py": GONE, WORKFLOW: GONE}
    changes[".gitignore"] = ".ruff_cache/\n"
    replace_main(garden.server, with_changes(changes))
    refuse(garden)
    assert list_shown(garden) == word(NO_TESTS, NO_CHECKS, NOT_IGNORED)
    let_time_pass(garden, hours=3)
    times = {show_time(flag["found_at"]) for flag in read_flags(garden)[0]}

    changes["tests/garden_test.py"] = FILES["tests/test_garden.py"]
    changes[".gitignore"] = "__pycache__\n.ruff_cache/\n"
    replace_main(garden.server, with_changes(changes))
    assert refuse(garden) == word(NO_CHECKS)
    entries = list_entries(garden)
    assert [entry.words for entry in entries] == word(NO_CHECKS)
    assert entries[0].found in times

    changes[".github/workflows/checks.yaml"] = FILES[WORKFLOW].replace(
        "on: pull_request\n", "on:\n  push:\n  pull_request:  # each one\n"
    )
    replace_main(garden.server, with_changes(changes))
    garden.start_well()
    assert list_entries(garden) == []
    assert list_story_stages(garden, "Far story") == ALL_PASSED


def test_mismatches_stay_while_the_repo_cannot_be_used(garden):
    """A refused start takes mismatches with git off the page, or adds them again."""
    story_id = add_story_to(garden, "Garden", "Far story")
    mismatches = [
        {"story_id": None, "detail": STRAY},
        {"story_id": story_id, "detail": "It has moved"},
    ]
    ledger.record_drift(garden.runner, mismatches, "Garden")
    replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))

    for _ in range(2):
        refuse(garden)
        assert list_shown(garden) == word(NO_STANDARDS)
        blocked = read_blocked(garden)
        assert len(re.findall(f"Git · doesn't match git, found {TIME}", blocked)) == 1
        assert blocked.count(STRAY) == 1
        assert blocked.count("It has moved") == 1


def test_an_interrupted_step_waits_and_then_goes_on(factory, garden, logins):
    """A refused start loses unfinished files, or the step doesn't start afterwards."""
    garden.write_script(building=[GARDEN_CODE | STILL_BUSY, {}])
    story_id = add_story_to(garden, "Garden", "Far story")
    with garden.environment():
        stop_during(garden, logins, "building")
    folder = garden.config.worktrees / f"story-{story_id}"
    unfinished = read_files(folder)
    replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))

    assert refuse(garden) == word(NO_STANDARDS)
    assert read_files(folder) == unfinished
    assert ask_for_work(factory, logins) == NOT_READY

    replace_main(garden.server, FILES)
    garden.start_well()
    # The second builder wrote nothing, so the code is the one that was unfinished.
    assert list_continued(garden) == [("building", 1)]
    assert list_story_stages(garden, "Far story") == ALL_PASSED


@pytest.mark.parametrize("problem", ["not reached", "unknown answer"])
def test_a_passing_problem_is_tried_again_after_half_an_hour(
    factory, garden, logins, problem
):
    """A short loss of internet stops a project for good, or is tried all the time."""
    add_story_to(garden, "Garden", "Far story")
    with serve(lambda _path: (500, b"")) as address:
        garden.address = f"{address}/garden.git"
        opening = 'Git said: "'
        if problem == "not reached":
            garden.address, opening = UNREACHABLE, NOT_REACHED
        refuse(garden)
        assert ask_for_work(factory, logins) == NOT_READY
        let_time_pass(garden, minutes=50)
        first_found = show_time(read_flags(garden)[0][0]["found_at"])
        started = datetime.now().astimezone()
        words = refuse(garden)
    assert len(words) == 1
    assert words[0].startswith(word(opening)[0])

    entries = list_entries(garden)
    assert [(entry.found, entry.words) for entry in entries] == [
        (first_found, words[0])
    ]
    times = list_times_in_half_an_hour(started)
    assert entries[0].last_line in [f"{NEXT_TRY}{time}." for time in times]

    # The half hour counts from the last try, not from the first.
    assert ask_for_work(factory, logins) == NOT_READY
    let_time_pass(garden, minutes=25)
    assert ask_for_work(factory, logins) == NOT_READY
    let_time_pass(garden, minutes=10)
    assert ask_for_work(factory, logins) == name_work("Far story")


def test_any_other_problem_lasts_until_a_good_start(factory, garden, logins):
    """A project is tried again although nothing changed, or never after that."""
    replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))
    refuse(garden)
    assert ask_for_work(factory, logins) == "No work.\n"
    add_story_to(garden, "Garden", "Far story")
    let_time_pass(garden, days=2)
    assert ask_for_work(factory, logins) == NOT_READY

    replace_main(garden.server, FILES)
    # A mismatch with git is no reason to hold back the whole project.
    run_git(garden.repository, "branch", "story-999")
    garden.start_well()
    assert STRAY in read_blocked(garden)
    add_story_to(garden, "Garden", "Farther story")
    assert ask_for_work(factory, logins) == name_work("Farther story")


def test_a_limit_and_a_factory_at_work_are_told_first(factory, garden, logins):
    """The owner reads "Not ready" although nothing could start anyway."""
    add_story_to(garden, "Garden", "Far story")
    replace_main(garden.server, with_changes({"STANDARDS.md": GONE}))
    refuse(garden)
    assert ask_for_work(factory, logins) == NOT_READY

    add_story_to(factory, "Factory", "Near story")
    factory.write_script(architecture_check=[stop_at_limit()])
    run_to_the_end(factory, logins)
    waiting = "Waiting for your 5 hour Claude limit until"
    assert ask_for_work(factory, logins).startswith(waiting)

    ledger.hold_runner_name(factory.runner, factory.config.runner_name)
    assert ask_for_work(factory, logins) == "Already running.\n"


@contextmanager
def serve_git_error(text):
    """Answer git with an error, in the form that git's own protocol has for it.

    The form is "ERR" in a packet, from "gitprotocol-pack" in git's documentation.
    The git that the factory uses reads it, so the words around the text are real.
    """
    line = f"ERR {text}\n"

    class GitError(BaseRequestHandler):
        def handle(self):
            self.request.recv(1024)
            self.request.sendall(f"{len(line) + 4:04x}{line}".encode())

    with ThreadingTCPServer(("127.0.0.1", 0), GitError) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"git://127.0.0.1:{server.server_address[1]}/garden.git"
        finally:
            server.shutdown()
            thread.join()


def test_a_name_and_a_servers_words_add_no_markup(garden):
    """A project's name or a server puts a link or a script on the page."""
    name = "Garden <b>& co</b>"
    with psycopg.connect(garden.admin_address) as admin:
        admin.execute(
            "update factory.entity set name = %s "
            "where kind = 'project' and name = 'Garden'",
            [name],
        )
    name_project(garden.config, name)
    with serve_git_error("<i>Closed</i>") as address:
        garden.address = address
        words = refuse(garden)

    assert len(words) == 1
    assert words[0].startswith(word('Git said: "', project=name)[0])
    assert "<i>Closed</i>" in words[0]
    # Markup would be missing from the text that is shown.
    assert list_shown(garden) == words
