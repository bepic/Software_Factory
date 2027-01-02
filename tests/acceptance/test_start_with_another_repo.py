"""After `factory forget-repo`, the next good start takes the repo at the address."""

from dataclasses import replace

import pytest
from blocked_repository import read_flags
from project import WRITE_TEST
from project_repositories import (
    FactoryWithAddress,
    GardenWithAddress,
    copy_server,
    create_server,
    publish,
    read_everything,
    read_files,
    read_main,
    read_remembered,
)
from second_project import FILES, GARDEN_CODE, add_story_to
from shown_page import ShownPage
from test_forget_repository import forget
from test_incomplete_repository import GONE, NO_STANDARDS, with_changes
from test_project_on_the_page import claim
from test_refused_repository import NOT_SET, OF_ANOTHER_PROJECT, refuse, word
from test_row_order import ALL_PASSED, list_story_stages

from factory import ledger
from factory.ledger import Result
from factory.workspace import find_commit, run_git


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def forget_repo_of(place):
    forget(place, place.logins, place.project)


def list_refs(place):
    return run_git(place.repository, "for-each-ref", "--format=%(refname)").split()


def list_commits(place):
    """List every commit that git has in the work folder, also those on no branch."""
    kinds = "--batch-check=%(objecttype) %(objectname)"
    objects = run_git(place.repository, "cat-file", "--batch-all-objects", kinds)
    rows = [row.split() for row in objects.splitlines()]
    return {name for kind, name in rows if kind == "commit"}


def list_open_flags(place):
    own, _ = read_flags(place)
    return [flag["detail"] for flag in own if flag["resolved_at"] is None]


def end_with_lost_commit(place, name, digit, is_merged=True):
    """Finish or end a story whose commit git doesn't have. Returns its warning."""
    commit = digit * 40
    add_story_to(place, place.project, name)
    job_id = claim(place, place.project)
    result = Result("passed", "Because", commit_sha=commit)
    if not is_merged:
        then = "test_writing"
        result = replace(result, result="waiting_on_owner", stage_if_approved=then)
    ledger.record_result(place.runner, job_id, result, run_id=None)
    if not is_merged:
        place.answer(approved=False)
    return f"Commit {commit[:10]} is in the ledger but not in git"


@pytest.mark.parametrize(
    ("project", "what"), [("Factory", "new history"), ("Garden", "another repo")]
)
def test_the_next_start_takes_only_the_new_repo(request, project, what):
    """The new repo is refused, or files, branches or commits of the old one stay."""
    place = request.getfixturevalue("near" if project == "Factory" else "garden")
    place.start_well()
    old_commits = list_commits(place)
    run_git(place.repository, "branch", "left-over")
    (place.repository / "__pycache__").mkdir()
    (place.repository / "__pycache__/old.pyc").write_text("Ignored by git")
    other = place.folder / "other.git"
    if what == "another repo":
        place.address = create_server(other)
    else:
        place.address = copy_server(place.server, other)
        publish(other, "New history", {}, start=None)
    forget_repo_of(place)

    place.start_well()

    assert read_files(place.repository) == read_main(place.address)
    assert "refs/heads/left-over" not in list_refs(place)
    new_commits = list_commits(place)
    assert new_commits
    assert not new_commits & old_commits, "Git still has commits of the old repo"
    remembered = [row["first_commit"] for row in read_remembered(place.admin_address)]
    assert len(remembered) == 2
    assert set(remembered) == old_commits | new_commits

    # The old row is still there, but the folder now belongs to the new repo.
    run_git(place.repository, "branch", "kept")
    place.start_well()
    assert "refs/heads/kept" in list_refs(place)


def test_a_refused_repo_leaves_the_old_folder(garden, near):
    """The old code is gone before the new repo is checked, or a check is left out."""
    garden.start_well()
    near.start_well()
    run_git(garden.repository, "branch", "left-over")
    forget_repo_of(garden)
    incomplete = with_changes({"STANDARDS.md": GONE})
    # Each refusal is also checked to change neither the ledger nor the work folder.
    for address, problem in (
        (None, NOT_SET),
        (near.address, OF_ANOTHER_PROJECT),
        (create_server(garden.folder / "incomplete.git", incomplete), NO_STANDARDS),
    ):
        garden.address = address
        assert refuse(garden) == word(problem)

    garden.address = create_server(garden.folder / "other.git")
    garden.start_well()
    assert read_files(garden.repository) == read_main(garden.address)
    assert "refs/heads/left-over" not in list_refs(garden)


def test_another_project_can_take_a_forgotten_repo(garden, near):
    """A repo stays taken for ever, or its first project can still use it too."""
    garden.start_well()
    forget_repo_of(garden)
    near.address = garden.address

    near.start_well()
    assert read_files(near.repository) == read_main(near.address)
    assert refuse(garden) == word(OF_ANOTHER_PROJECT)


def test_a_project_that_forgot_nothing_keeps_its_folder(garden, near):
    """Factory's first good start empties a folder that is in use, as if it had moved.

    So does the start of any project after another one has forgotten its repo.
    """
    garden.start_well()
    forget_repo_of(garden)
    # Nobody has pushed this commit, so git here has the only copy.
    run_git(near.repository, "checkout", "--quiet", "-b", "under-way")
    run_git(near.repository, "commit", "--quiet", "--allow-empty", "--message", "Mine")
    commit = find_commit(near.repository, "under-way")
    garden_folder = read_everything(garden.repository)

    for _ in range(2):
        near.start_well()
        assert "refs/heads/under-way" in list_refs(near)
        assert find_commit(near.repository, "under-way") == commit
    assert read_everything(garden.repository) == garden_folder


def test_only_stories_from_before_are_not_compared(garden, near):
    """Old stories are flagged for ever, or later ones or other projects' never are."""
    garden.start_well()
    old = [
        end_with_lost_commit(garden, "Merged before", "a"),
        end_with_lost_commit(garden, "Ended before", "b", is_merged=False),
    ]
    garden.start_well()
    assert sorted(list_open_flags(garden)) == old
    near_flag = end_with_lost_commit(near, "Near story", "c")
    forget_repo_of(garden)
    garden.address = create_server(garden.folder / "other.git")

    garden.start_well()
    assert list_open_flags(garden) == []

    later = end_with_lost_commit(garden, "Finished after", "d")
    garden.start_well()
    near.start_well()
    assert list_open_flags(garden) == [later]
    assert list_open_flags(near) == [near_flag]


def read_story(place, story_id):
    """Return what the page shows once this story is opened."""
    page = ShownPage(place.config.status_page.read_text())
    entry_id = f"story-{story_id}"
    return page.read_shown(entry_id, within=page.find(entry_id))


def test_a_finished_story_keeps_its_page_and_the_next_is_built(factory, garden):
    """An old story loses its steps or costs, or the new repo can't be built in."""
    # In the new repo, the second story has to write the same again.
    garden.write_script(test_writing=[WRITE_TEST] * 2, building=[GARDEN_CODE] * 2)
    story_id = add_story_to(factory, "Garden", "Far story")
    garden.start_well()
    assert list_story_stages(factory, "Far story") == ALL_PASSED
    before = read_story(garden, story_id)
    assert "Far story" in before
    old = garden.address
    old_files = read_main(old)
    forget_repo_of(garden)
    garden.address = create_server(garden.folder / "other.git", FILES)

    garden.start_well()
    assert read_story(garden, story_id) == before

    add_story_to(factory, "Garden", "Next story")
    garden.start_well()
    assert list_story_stages(factory, "Next story") == ALL_PASSED
    assert read_main(garden.address) == old_files
    assert read_main(old) == old_files
