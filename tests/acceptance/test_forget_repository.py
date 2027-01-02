"""`factory forget-repo` unties a project from the repo that the ledger remembers."""

import psycopg
import pytest
from added_projects import (
    add_project,
    add_well,
    assert_refused,
    read_sorted_ledger,
    remember,
    run_as_owner,
)
from project_repositories import read_remembered
from second_project import add_story_to
from test_add_project import NOT_REMEMBERED
from test_project_on_the_page import finish

PROJECTS = ("Factory", "Garden")


@pytest.fixture
def two_repos(factory, logins):
    """Two projects, each with a remembered repo."""
    remember(factory, "Factory", "a")
    add_well(factory, logins, "Garden")
    remember(factory, "Garden", "b")


def forget(factory, logins, project):
    """Forget the repo of this project with only the owner's login."""
    result = run_as_owner(factory, logins, "forget-repo", project)
    assert result.returncode == 0, f"It was not forgotten: {result.stderr}"
    return result.stdout


def sort_rows(rows):
    return sorted(rows, key=lambda row: row["first_commit"])


@pytest.mark.usefixtures("two_repos")
@pytest.mark.parametrize("project", PROJECTS)
def test_a_forgotten_repo_stays_with_the_time(factory, logins, test_ledger, project):
    """The row is deleted, has no time, or the other project's repo is forgotten."""
    before = sort_rows(read_remembered(test_ledger.admin_address))
    place = PROJECTS.index(project)
    [started] = factory.read("select clock_timestamp() as time")

    printed = forget(factory, logins, project)

    assert printed == (
        f'Forgot the repo of "{project}". '
        "The next start remembers the repo at its address.\n"
    )
    [ended] = factory.read("select clock_timestamp() as time")
    after = sort_rows(read_remembered(test_ledger.admin_address))
    assert len(after) == 2
    assert after[1 - place] == before[1 - place]
    changed = after[place].items() - before[place].items()
    assert len(changed) == 1, changed
    [(column, time)] = changed
    assert before[place][column] is None
    assert started["time"] <= time <= ended["time"]


@pytest.mark.usefixtures("two_repos")
@pytest.mark.parametrize("project", PROJECTS)
def test_an_unfinished_story_is_finished_first(factory, logins, test_ledger, project):
    """Work is cut off from its repo, or a finished or foreign story stops this."""
    [other] = set(PROJECTS) - {project}
    add_story_to(factory, project, "Done before")
    finish(factory, project, "passed")
    add_story_to(factory, project, "Deeper pond")
    add_story_to(factory, other, "Elsewhere")

    def refuse(words):
        before = read_sorted_ledger(test_ledger.admin_address)
        result = run_as_owner(factory, logins, "forget-repo", project)
        assert_refused(result, words)
        assert read_sorted_ledger(test_ledger.admin_address) == before

    refuse('"Deeper pond" must be finished first.')

    # One is blocked and one is queued. Neither is at work right now.
    finish(factory, project, "blocked", stage_if_approved="building")
    add_story_to(factory, project, "Roses")
    refuse('"Deeper pond", "Roses" must be finished first.')


@pytest.mark.parametrize("project", PROJECTS)
def test_without_a_remembered_repo_there_is_nothing_to_forget(
    factory, logins, test_ledger, project
):
    """The owner is told of a success, or a second try changes the first time."""
    words = f'No repo is remembered for "{project}".'
    remember(factory)
    add_well(factory, logins, "Garden")
    if project == "Factory":
        remember(factory, "Garden", "b")
        forget(factory, logins, "Factory")
    before = read_sorted_ledger(test_ledger.admin_address)

    assert_refused(run_as_owner(factory, logins, "forget-repo", project), words)

    assert read_sorted_ledger(test_ledger.admin_address) == before


@pytest.mark.usefixtures("two_repos")
def test_only_a_forgotten_repo_is_free(factory, logins, test_ledger):
    """Two projects share a repo, one has two, or a forgotten one stays taken."""
    forget(factory, logins, "Garden")
    remember(factory, "Factory", "a")
    with pytest.raises(psycopg.errors.RaiseException):
        remember(factory, "Garden", "a")
    remember(factory, "Garden", "c")
    with pytest.raises(psycopg.errors.RaiseException):
        remember(factory, "Garden", "b")

    forget(factory, logins, "Factory")
    remember(factory, "Factory", "b")
    forget(factory, logins, "Garden")
    with pytest.raises(psycopg.errors.RaiseException):
        remember(factory, "Garden", "b")
    # A repo can also come back to the project that forgot it.
    remember(factory, "Garden", "c")

    rows = read_remembered(test_ledger.admin_address)
    assert sorted(row["first_commit"][0] for row in rows) == ["a", "b", "b", "c", "c"]


@pytest.mark.usefixtures("two_repos")
def test_no_project_is_added_while_the_repo_of_factory_is_forgotten(factory, logins):
    """A mistyped address claims Factory's repo for a new project."""
    forget(factory, logins, "Factory")

    assert_refused(add_project(factory, logins, "Allotment"), NOT_REMEMBERED)
