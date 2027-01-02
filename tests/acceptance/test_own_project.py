"""A start of the factory is for one project, and leaves the other one alone."""

import re
import shlex
import sys
import time

import psycopg
import pytest
from claude_limits import HOUR, ask_for_work
from interruptions import (
    STILL_BUSY,
    count_interruptions,
    run_with_a_sleep,
    stop_during,
)
from project import ADD, GOOD_SCRIPT, WRITE_CODE, run_command, write_settings
from recorded_changes import copy
from second_project import (
    GARDEN_CODE,
    Garden,
    add_story_to,
    name_project,
    start_factory,
)
from test_row_order import (
    ALL_PASSED,
    MULTIPLY,
    TWO_TESTS,
    list_claims,
    list_story_stages,
)

from factory import ledger
from factory.workspace import run_git

SEVERAL_PROJECTS = "The ledger has several projects. Say which one is meant."
# One program, because a short-lived one could end while it is being frozen.
WAIT_TO_BE_RELEASED = """
import pathlib, time
pathlib.Path("../../reached").touch()
while not pathlib.Path("../../released").exists():
    time.sleep(0.05)
"""
CALLS_WITHOUT_A_PROJECT = {
    "claim_job": lambda runner: ledger.claim_job(runner, "me"),
    "requeue_interrupted_jobs": lambda runner: ledger.requeue_interrupted_jobs(
        runner, "me"
    ),
    "record_drift": lambda runner: ledger.record_drift(runner, []),
}


@pytest.fixture
def garden(factory, logins, test_ledger):
    garden = Garden(factory, logins, test_ledger.admin_address)
    factory.write_script()
    garden.write_script(building=[GARDEN_CODE])
    return garden


def list_open_flags(factory):
    """List the project and the words of each open flag."""
    rows = factory.read(
        "select project.name, flag.detail from factory.drift_flag flag "
        "join factory.entity project on project.id = flag.project_id "
        "where flag.resolved_at is null order by project.name, flag.id"
    )
    return [(row["name"], row["detail"]) for row in rows]


def stop_at_limit():
    """Return what an agent does that reaches a Claude limit after some work."""
    limit = {"kind": "five_hour", "resets_at": time.time() + HOUR}
    return {"say": [{"usage": {"input_tokens": 42}}, {"limit": limit}], "exit": 1}


@pytest.mark.parametrize(
    ("project", "other"), [("Factory", "Garden"), ("Garden", "Factory")]
)
def test_a_start_takes_only_steps_of_its_project(
    factory, garden, logins, project, other
):
    """An older step of another project runs, or a start without a name is refused."""
    add_story_to(factory, other, "Older story")
    add_story_to(factory, project, "Own story")

    if project == "Garden":
        garden.start()
    else:
        start_factory(factory, logins)

    assert list_claims(factory) == ["Own story"] * 7
    assert list_story_stages(factory, "Own story") == ALL_PASSED


@pytest.mark.usefixtures("garden")
def test_a_step_of_another_project_cannot_be_asked_for_by_number(factory):
    """The number of a step gets past the check of its project."""
    add_story_to(factory, "Factory", "Near story")
    [job] = factory.list_jobs()
    [row] = factory.read(
        "select string_agg(pg_get_function_arguments(oid), ', ') as arguments "
        "from pg_proc where proname = 'claim_job' "
        "and pronamespace = 'factory'::regnamespace"
    )
    # The story leaves open what this is called, and if it takes an id or a name.
    found = re.search(r"\b(p_\w*project\w*) (\w+)", row["arguments"])
    assert found, f"claim_job can't be told the project: {row['arguments']}"

    def claim_for(project):
        project_id = ledger.find_entity(factory.owner, "project", project)
        return factory.runner.execute(
            "select factory.claim_job(p_claimed_by => 'me', p_job_id => %s, "
            f"{found[1]} => %s)",
            [job["id"], project_id if found[2] == "bigint" else project],
        ).fetchone()[0]

    assert claim_for("Garden") is None
    assert claim_for("Factory") == job["id"]


def test_an_interrupted_step_waits_for_a_start_of_its_project(factory, garden, logins):
    """A start for Garden puts back a step of Factory, whose files it can't see."""
    add_story_to(factory, "Factory", "Near story")
    factory.write_script(building=[STILL_BUSY, WRITE_CODE])
    stop_during(factory, logins, "building")

    garden.start()
    assert factory.list_stages()[-1] == ("building", 0, "claimed")
    assert count_interruptions(factory) == 0

    start_factory(factory, logins)
    assert count_interruptions(factory) == 1
    assert list_story_stages(factory, "Near story") == ALL_PASSED


def test_a_row_keeps_its_order_in_the_second_project(
    factory, garden, logins, test_ledger
):
    """In Garden, a row is mixed up, or an interrupted step isn't continued."""
    second, first = (add_story_to(factory, "Garden", name) for name in ("B", "A"))
    # The command takes only rows of Factory for now, so the admin adds this one.
    with psycopg.connect(test_ledger.admin_address) as admin:
        admin.execute(
            "insert into factory.row_place (story_id, row_number, position) "
            "values (%s, 1, 1), (%s, 1, 2)",
            [first, second],
        )
    both = {"write": {"src/calculator.py": f"{ADD}\n\n{MULTIPLY}"}}
    garden.write_script(
        test_writing=TWO_TESTS, building=[STILL_BUSY, GARDEN_CODE, both]
    )

    with garden.environment():
        stop_during(garden, logins, "building")
    garden.start()

    # The interrupted step was started twice.
    assert list_claims(factory) == ["A"] * 8 + ["B"] * 7
    assert list_story_stages(factory, "B") == ALL_PASSED


def test_the_fourth_interruption_asks_in_the_second_project(factory, garden):
    """The step is asked for without its project, so the start fails at a limit."""
    add_story_to(factory, "Garden", "Far story")
    garden.write_script(building=[stop_at_limit()] * 4)

    for _ in range(3):
        garden.start()
        assert factory.list_stages()[-1] == ("building", 0, "queued")
    garden.start()

    assert factory.list_stages()[-1] == ("building", 0, "blocked")
    assert "interrupted 4 times" in factory.last_verdict()["reason"]


def test_a_sleep_is_survived_in_the_second_project(factory, garden, logins):
    """The step is put back without its project, so the start fails after a sleep."""
    # Nothing is queued yet. This only shows that the factory starts for Garden.
    garden.start()
    add_story_to(factory, "Garden", "Far story")
    wait = f"exec {shlex.join([sys.executable, '-c', WAIT_TO_BE_RELEASED])}"
    broken = GARDEN_CODE | {"shell": wait, "say": [], "exit": 1}
    garden.write_script(building=[broken, {}])

    with garden.environment():
        run_with_a_sleep(garden, logins)

    assert count_interruptions(factory) == 1
    assert list_story_stages(factory, "Far story") == ALL_PASSED


@pytest.mark.usefixtures("garden")
def test_an_unknown_project_stops_the_start_before_anything_happens(factory, logins):
    """A typing mistake in the settings fetches code, adds flags or starts a step."""
    add_story_to(factory, "Factory", "Near story")
    add_story_to(factory, "Garden", "Far story")
    run_git(factory.repository, "branch", "story-999")
    fetched = factory.folder / "fetched"
    touch = [sys.executable, "-c", f"open({str(fetched)!r}, 'w').close()"]
    factory.change_command("fetch", touch)
    name_project(factory.config, "Gardn")

    result = run_command(factory, logins, "run")

    assert result.stderr.strip() == 'The ledger has no project named "Gardn".'
    assert result.returncode != 0
    assert not fetched.exists(), "It fetched code"
    assert factory.read("select * from factory.drift_flag") == []
    assert list_claims(factory) == []


@pytest.mark.parametrize(
    ("demoable", "last_step"),
    [
        (False, ("architecture_record", "passed")),
        (True, ("demo", "waiting_on_owner")),
    ],
    ids=["finished", "unfinished"],
)
def test_no_story_is_compared_with_the_repo_of_another_project(
    factory, garden, logins, demoable, last_step
):
    """A story is flagged because its commit isn't in the other project's repo."""
    stories = {"Factory": "Near story", "Garden": "Far story"}
    for project, name in stories.items():
        add_story_to(factory, project, name, demoable)

    for _ in range(2):
        garden.start()
        start_factory(factory, logins)

    for name in stories.values():
        assert list_story_stages(factory, name)[-1] == last_step
    assert factory.read("select * from factory.drift_flag") == []


def test_each_start_changes_only_flags_of_its_project(factory, garden, logins):
    """A start clears a flag of another project, or takes it for its own."""
    for repository in (factory.repository, garden.repository):
        run_git(repository, "branch", "story-999")
    words = "Branch story-999 belongs to no story"

    garden.start()
    assert list_open_flags(factory) == [("Garden", words)]
    start_factory(factory, logins)
    assert list_open_flags(factory) == [("Factory", words), ("Garden", words)]

    run_git(garden.repository, "branch", "-D", "story-999")
    garden.start()
    assert list_open_flags(factory) == [("Factory", words)]


def test_a_branch_of_another_projects_story_is_flagged(factory, garden, logins):
    """A branch in the wrong repo isn't noticed, or its flag stops the other story."""
    story_id = add_story_to(factory, "Factory", "Near story")
    run_git(garden.repository, "branch", f"story-{story_id}")

    garden.start()
    words = f"Branch story-{story_id} belongs to no story"
    assert list_open_flags(factory) == [("Garden", words)]

    start_factory(factory, logins)
    assert list_story_stages(factory, "Near story") == ALL_PASSED


def test_a_start_for_another_project_finds_no_name_for_a_change(factory, garden):
    """The factory's own change gets the title of a commit in Garden's repo."""
    # Garden's repo holds exactly the factory's files, so a search would find them.
    settings = garden.folder / "factory.toml"
    write_settings(settings, garden.config)
    garden.commit("Not the factory's", {"factory.toml": settings.read_text()})
    for name in ("pyproject.toml", "uv.lock", "src"):
        copy(garden.repository / name, garden.folder / name)

    garden.start()

    changes = ledger.list_factory_changes(factory.runner)
    assert [(one["commit_sha"], one["name"]) for one in changes] == [(None, None)]


@pytest.mark.usefixtures("garden")
@pytest.mark.parametrize("operation", CALLS_WITHOUT_A_PROJECT)
def test_with_several_projects_the_ledger_does_not_guess(factory, operation):
    """A call that names no project changes the work of all of them."""
    with pytest.raises(psycopg.errors.RaiseException) as caught:
        CALLS_WITHOUT_A_PROJECT[operation](factory.runner)
    assert caught.value.diag.message_primary == SEVERAL_PROJECTS


def test_a_claude_limit_counts_for_all_projects(factory, garden, logins):
    """Work of Factory is announced although Garden used up the shared allowance."""
    add_story_to(factory, "Garden", "Far story")
    add_story_to(factory, "Factory", "Near story")
    garden.write_script(**GOOD_SCRIPT, architecture_check=[stop_at_limit()])

    garden.start()

    waiting = "Waiting for your 5 hour Claude limit until"
    assert ask_for_work(factory, logins).startswith(waiting)
