"""A repo that can't be used is refused in clear words, before anything happens."""

import re
import socket
from datetime import datetime

import pytest
from blocked_repository import (
    NEXT_TRY,
    OPENING,
    START_AGAIN,
    list_entries,
    read_flags,
)
from claude_limits import list_times_in_half_an_hour
from project import run_command
from project_repositories import (
    SETTING,
    FactoryWithAddress,
    GardenWithAddress,
    copy_server,
    create_server,
    publish,
    read_everything,
    read_remembered,
    serve,
)
from second_project import FILES, add_story_to, name_project
from test_project_settings import read_ledger
from test_row_order import ALL_PASSED, list_story_stages

from factory.workspace import run_git

NOT_SET = (
    "Its address is not set. Add FACTORY_PROJECT_REPOSITORY to the project's "
    "project.env."
)
HAS_LOGIN = (
    "Its address contains a login. Write it like https://github.com/name/repo, and "
    "put the token in GH_TOKEN."
)
NOT_REACHED = "It can't be reached. Check the internet connection, then start again."
TOKEN_REFUSED = (
    "GitHub refused the token. It may be missing, expired or mistyped. Create a new "
    "one and put it in GH_TOKEN."
)
NOT_FOUND = (
    "GitHub finds no repo at this address, or the token may not open it. Check the "
    "address, and check on GitHub that the token includes this repo."
)
NO_MAIN = (
    "It has no branch named main. Create that branch on GitHub, with at least one "
    "commit."
)
OF_ANOTHER_PROJECT = 'This is the repo of the project "Factory". Correct the address.'
NOT_FROM_BEFORE = (
    "This is another repo than before, or its history was rewritten. Correct the "
    "address. If you want the new one, forget the old one with: "
    'factory forget-repo "{project}"'
)
GIT_SAID = r'Git said: "(.+)"\. Start again\. If it comes back, ask Claude about it\.'
TOKEN = "ghp_Secret"
# Hands the token to git, as gh does for GitHub in the container.
WITH_LOGIN = {
    "GH_TOKEN": TOKEN,
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "credential.helper",
    "GIT_CONFIG_VALUE_0": '!f() { echo username=token; echo "password=$GH_TOKEN"; }; f',
}


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def queue_work(place):
    """Add a step, and a branch that a start would flag."""
    add_story_to(place, place.project, "Waiting story")
    run_git(place.repository, "branch", "story-999")


def refuse(place, *arguments, **variables):
    """Return the words of a start that changed nothing but what the page shows."""

    def read_all():
        tables = read_ledger(place.admin_address)
        del tables["drift_flag"]
        own, others = read_flags(place)
        tasks = place.folder / "tasks.jsonl"
        return {
            "the ledger": tables,
            "flags of other projects": others,
            "its flags": own,
            "the work folder": read_everything(place.repository),
            "the started agents": tasks.read_text() if tasks.exists() else "",
        }

    arguments = arguments or ("run",)
    before = read_all()
    started = datetime.now().astimezone()
    result = place.command(*arguments, **variables)
    assert result.returncode != 0, f"It was not refused: {result.stdout}"
    words = " ".join(result.stderr.split())
    after = read_all()
    if arguments == ("run",):
        is_about_repo = words.startswith(OPENING)
        assert result.returncode == (3 if is_about_repo else 1), words
        if is_about_repo:
            del before["its flags"]
            check_page(place, words, started)
    for name, content in before.items():
        assert after[name] == content, f"The refused start changed {name}"
    return words


def check_page(place, words, started):
    """Check that the page shows this problem once, and says when it goes on."""
    entries = list_entries(place)
    assert [entry.words for entry in entries] == [words]
    if NOT_REACHED in words or "Git said: " in words:
        times = list_times_in_half_an_hour(started)
        assert entries[0].last_line in [f"{NEXT_TRY}{time}." for time in times]
    else:
        assert entries[0].last_line == START_AGAIN


def word(problem, project="Garden"):
    return f'The repo of "{project}" can\'t be used yet. {problem}'


@pytest.mark.parametrize(
    "command",
    [["run"], ["plan", "Garden"], ["check-examples", "Beds"]],
    ids=lambda command: command[0],
)
def test_another_project_needs_an_address(garden, command):
    """A command works without an address, or takes an empty one for a real one."""
    garden.add_examples("Beds")
    queue_work(garden)
    for address in (None, ""):
        garden.address = address
        assert refuse(garden, *command) == word(NOT_SET)


def test_older_refusals_come_first(garden, near):
    """The owner corrects an address, although the start is for the wrong project."""
    near.add_examples("Near beds")
    garden.address = None
    for kind, command, name in (
        ("workstream", "plan", "Main work"),
        ("effort", "check-examples", "Near beds"),
    ):
        assert refuse(garden, command, name) == (
            f'The {kind} "{name}" belongs to the project "Factory", '
            'but this start is for "Garden".'
        )
    name_project(garden.config, "Gardn")
    assert refuse(garden) == 'The ledger has no project named "Gardn".'
    name_project(garden.config, "Garden")
    assert refuse(garden) == word(NOT_SET)


@pytest.mark.parametrize("login", [TOKEN, f"name:{TOKEN}"])
def test_a_login_in_the_address_is_refused(garden, login):
    """Git stores the token where agents can read it, or the refusal shows it."""
    queue_work(garden)
    garden.address = f"https://{login}@github.com/name/garden"
    assert refuse(garden) == word(HAS_LOGIN)


@pytest.mark.parametrize("where", ["unknown name", "closed port"])
def test_an_unreachable_repo_is_refused(garden, where):
    """The owner sees git's raw words when the internet is gone."""
    queue_work(garden)
    # This ending is reserved for names that never exist.
    garden.address = "https://github.invalid/name/garden"
    if where == "closed port":
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        garden.address = f"http://127.0.0.1:{port}/garden.git"
    assert refuse(garden) == word(NOT_REACHED)


@pytest.mark.parametrize(
    ("code", "variables", "problem"),
    [
        (401, {}, TOKEN_REFUSED),
        (401, WITH_LOGIN, TOKEN_REFUSED),
        (404, WITH_LOGIN, NOT_FOUND),
    ],
    ids=["no token", "wrong token", "not found"],
)
def test_a_repo_that_the_token_does_not_open_is_refused(
    garden, code, variables, problem
):
    """A missing token, a wrong one and a wrong address are taken for each other."""
    queue_work(garden)
    with serve(lambda _path: (code, b"")) as address:
        garden.address = f"{address}/garden.git"
        assert refuse(garden, **variables) == word(problem)


@pytest.mark.parametrize("files", [None, FILES], ids=["empty", "other branch"])
def test_a_repo_without_main_is_refused(garden, files):
    """Another branch is taken for main, or an empty repo gives git's raw words."""
    queue_work(garden)
    place = garden.folder / "other.git"
    garden.address = create_server(place, files, branch="master")
    assert refuse(garden) == word(NO_MAIN)


def test_a_repo_of_another_project_is_refused(garden, near):
    """Two projects change the same code, if the address looks different."""
    near.start_well()
    good = garden.address
    garden.address = copy_server(near.server, garden.folder / "fork.git")
    publish(garden.address, "Newer", {"docs/fork.md": "# Fork\n"})
    queue_work(garden)

    assert refuse(garden) == word(OF_ANOTHER_PROJECT)

    garden.address = good
    garden.start_well()
    assert len(read_remembered(garden.admin_address)) == 2


@pytest.mark.parametrize(
    ("project", "what"), [("Factory", "another repo"), ("Garden", "new history")]
)
def test_another_repo_than_before_is_refused(request, project, what):
    """Work lands in the wrong repo, or the wrong one is remembered from then on."""
    place = request.getfixturevalue("near" if project == "Factory" else "garden")
    place.start_well()
    good = place.address
    other = place.folder / "other.git"
    if what == "another repo":
        place.address = create_server(other)
    else:
        place.address = copy_server(place.server, other)
        publish(other, "New history", {}, start=None)
    queue_work(place)

    assert refuse(place) == word(NOT_FROM_BEFORE.format(project=project), project)

    place.address = good
    place.start_well()


def test_any_other_problem_is_told_without_the_address_and_the_token(garden):
    """The owner sees no cause, a wrong cause, the address or the token."""
    queue_work(garden)
    # The server answers, so the internet connection is fine.
    with serve(lambda _path: (500, f"No {TOKEN}".encode())) as address:
        garden.address = f"{address}/garden.git"
        words = refuse(garden, **WITH_LOGIN)

    found = re.fullmatch(re.escape(word("")) + GIT_SAID, words)
    assert found, words
    assert "The requested URL returned error: 500" in found[1]
    assert "the repo" in found[1]
    assert address not in words
    assert TOKEN not in words


def test_a_refusal_leaves_the_project_factory_alone(
    factory, garden, logins, monkeypatch
):
    """Factory needs an address too, or is stopped or changed by Garden's problem."""
    queue_work(garden)
    garden.address = None
    before = read_everything(factory.repository)
    assert refuse(garden) == word(NOT_SET)
    assert read_everything(factory.repository) == before

    add_story_to(factory, "Factory", "Near story")
    factory.write_script()
    # This is how a setting arrives in the container when it is not set.
    monkeypatch.setenv(SETTING, "")
    result = run_command(factory, logins, "run")
    assert result.returncode == 0, result.stderr
    assert list_story_stages(factory, "Near story") == ALL_PASSED
    assert read_remembered(garden.admin_address) == []
