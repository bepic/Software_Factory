"""During a run, each story starts from the main of that moment, and then keeps it.

The steps of two new stories take turns: first both first steps, then both second ones.
"""

import pytest
from blocked_repository import list_entries, replace_main
from interruptions import count_interruptions
from moving_main import Connection, merge_in_shell
from project import say
from project_repositories import FactoryWithAddress, GardenWithAddress, publish
from second_project import FILES, add_story_to
from test_incomplete_repository import NO_STANDARDS, NOT_REACHED, word
from test_row_order import FIRST_STEP, list_claims, list_story_jobs, list_story_stages

from factory import ledger

# Notes which version of main the agent of a step has in its folder.
READ = "cat docs/garden.md >> ../../read"
STOP = say("ask_owner")
ASKS = {"shell": READ} | STOP


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithAddress(factory, logins, test_ledger.admin_address)


@pytest.fixture
def near(factory, logins, test_ledger):
    return FactoryWithAddress(factory, logins, test_ledger.admin_address)


def read_and_merge(place, text):
    """Return what an agent does that reads, and then sees main change."""
    change = f"echo '{text}' > docs/garden.md"
    return {"shell": f"{READ} && {merge_in_shell(place.server, change)}"}


def list_read(place):
    return (place.folder / "read").read_text().splitlines()


def test_each_story_starts_from_the_main_of_that_moment(garden):
    """A story starts from old code, or the fetch changes files that others read."""
    # The planner reads the work folder, which is named "project" here.
    look_there = "cat ../../project/docs/garden.md >> ../../read_there"
    garden.write_script(
        architecture_check=[
            read_and_merge(garden, "# Newest"),
            {"shell": f"{READ} && {look_there}"},
        ],
        test_writing=[ASKS, ASKS],
    )
    for name in ("First", "Second"):
        add_story_to(garden, "Garden", name)

    garden.start_well()

    assert list_claims(garden) == ["First", "Second"] * 2
    assert list_read(garden) == ["# Garden", "# Newest", "# Garden", "# Newest"]
    there = (garden.folder / "read_there").read_text()
    assert there == "# Garden\n", "The fetch changed the folder that the planner reads"


@pytest.mark.parametrize("how", ["question", "block"])
def test_a_story_has_begun_with_any_result_of_its_first_step(garden, how):
    """After a question or a block, a story moves to a newer main."""
    # An architect may change nothing, so its step is blocked if it does.
    stopped = {"question": STOP, "block": {"write": {"docs/mine.md": "Mine\n"}}}[how]
    garden.write_script(
        architecture_check=[stopped, read_and_merge(garden, "# Newest"), ASKS],
        test_writing=[STOP, STOP],
    )
    add_story_to(garden, "Garden", "Begun")
    garden.start_well()
    state = {"question": "waiting_on_owner", "block": "blocked"}[how]
    assert list_story_stages(garden, "Begun") == [(FIRST_STEP, state)]
    publish(garden.server, "Newer", {"docs/garden.md": "# Newer\n"})
    garden.answer(True)
    add_story_to(garden, "Garden", "New")

    garden.start_well()

    assert list_read(garden) == ["# Garden", "# Newest"]


def test_an_interrupted_first_step_starts_again_from_the_newest_main(garden):
    """A story counts as begun although its first step has no result."""
    garden.write_script(
        architecture_check=[read_and_merge(garden, "# Newest"), ASKS],
        test_writing=[STOP],
    )
    for name in ("Other", "Interrupted"):
        add_story_to(garden, "Garden", name)
    [job] = list_story_jobs(garden, "Interrupted")
    # This is how a run that is killed leaves its step behind.
    name = garden.config.runner_name
    assert ledger.claim_job(garden.runner, name, job["id"], "Garden") == job["id"]

    garden.start_well()

    assert count_interruptions(garden) == 1
    assert list_read(garden) == ["# Garden", "# Newest"]


@pytest.mark.parametrize(
    ("problem", "words"), [("cut off", NOT_REACHED), ("incomplete", NO_STANDARDS)]
)
def test_a_first_step_without_a_good_fetch_waits_for_the_next_start(
    garden, problem, words
):
    """It starts from old code, counts as interrupted, or later steps overtake it."""
    connection = Connection(garden)
    if problem == "cut off":
        breaks = connection.cut_in_shell
    else:
        breaks = merge_in_shell(garden.server, "rm STANDARDS.md")
    garden.write_script(
        architecture_check=[{"shell": breaks}, {"shell": READ}],
        test_writing=[STOP, STOP],
    )
    for name in ("First", "Second"):
        add_story_to(garden, "Garden", name)

    # The story leaves open what such a run exits with.
    garden.command("run", **connection.variables)

    assert list_claims(garden) == ["First"]
    assert list_story_stages(garden, "First") == [
        (FIRST_STEP, "passed"),
        ("test_writing", "queued"),
    ]
    assert list_story_stages(garden, "Second") == [(FIRST_STEP, "queued")]
    assert [entry.words for entry in list_entries(garden)] == word(words)

    connection.repair()
    replace_main(garden.server, FILES | {"docs/garden.md": "# Solved\n"})
    garden.start_well(**connection.variables)

    assert list_entries(garden) == []
    assert list_read(garden) == ["# Solved"]
    assert list_claims(garden) == ["First", "Second", "First", "Second"]
    assert count_interruptions(garden) == 0
    assert {job["fix_round"] for job in garden.list_jobs()} == {0}


def test_a_run_without_an_address_fetches_once_as_before(near):
    """Without the setting, a run is refused or fetches before each story."""
    fetched = near.folder / "fetched"
    fetch = f"echo once >> '{fetched}'; git fetch --quiet origin main"
    near.change_command("fetch", ["sh", "-c", fetch])
    near.write_script(
        architecture_check=[
            read_and_merge(near, "# Second"),
            ASKS,
            read_and_merge(near, "# Third"),
            ASKS,
        ],
        test_writing=[STOP] * 4,
    )
    good = near.address
    for address in (None, good):
        near.address = address
        for name in ("First", "Second"):
            add_story_to(near, "Factory", f"{name} at {address}")
        near.start_well()

    assert list_read(near) == ["# Garden", "# Garden", "# Second", "# Third"]
    assert fetched.read_text() == "once\n"
