"""`factory check-work` looks at all projects, Factory first and then by name.

Allotment comes before Factory in the alphabet, and its work is newer than Garden's. So
neither the names alone nor the age of the work gives the right order.
"""

import time

from added_projects import add_well, remember, run_as_owner
from second_project import add_story_to
from story_rows import find_story

from factory import ledger

# The project that comes last has the oldest work.
PROJECTS = ("Garden", "Allotment", "Factory")


def add_work(factory, logins):
    remember(factory)
    add_well(factory, logins, "Garden", "Allotment")
    for project in PROJECTS:
        add_story_to(factory, project, f"{project} story")


def ask(factory, logins):
    """Ask with only the owner's login: no address, no token and no project."""
    result = run_as_owner(factory, logins, "check-work")
    assert result.returncode == 0, result.stderr
    return result.stdout


def name_work(project):
    return f"Work: Check against decisions of {project} story\n"


def name_repository(project):
    return (
        f'Not ready: the repo of "{project}" can\'t be used yet. '
        "The status page says why.\n"
    )


def hold_back(factory, project):
    """Flag the story of this project, so that nothing is left to do there."""
    story_id = find_story(factory, f"{project} story")
    flag = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [flag], project)


def refuse_repository(factory, project):
    """Record what a start does for a repo that lacks something."""
    problem = (
        f'The repo of "{project}" can\'t be used yet. '
        "It lacks: STANDARDS.md. Add them to main."
    )
    flag = {"story_id": None, "detail": problem}
    ledger.record_drift(factory.runner, [flag], project)


def test_work_is_named_in_the_order_of_the_projects(factory, logins):
    """The oldest work is named, or a project's work is missed."""
    add_work(factory, logins)
    for project in ("Factory", "Allotment", "Garden"):
        assert ask(factory, logins) == name_work(project)
        hold_back(factory, project)
    assert ask(factory, logins) == "No work.\n"


def test_the_first_project_that_is_not_ready_is_named(factory, logins):
    """The wrong repo is named, or one that isn't ready hides work elsewhere."""
    add_work(factory, logins)
    for project in PROJECTS:
        refuse_repository(factory, project)
    assert ask(factory, logins) == name_repository("Factory")
    hold_back(factory, "Factory")
    assert ask(factory, logins) == name_repository("Allotment")

    # A good start of Garden clears its problem.
    ledger.record_drift(factory.runner, [], "Garden")
    assert ask(factory, logins) == name_work("Garden")


def test_a_limit_and_a_run_of_one_project_count_for_all(factory, logins):
    """Factory is started while another project waits for Claude or is at work."""
    add_work(factory, logins)
    runner, name = factory.runner, factory.config.runner_name
    run_id = ledger.start_run(
        runner,
        agent_id=ledger.find_entity(factory.owner, "agent", "architect"),
        subject_id=find_story(factory, "Garden story"),
        stage="architecture_check",
        tool="claude",
        model="test-model",
        billing="subscription",
        job_id=ledger.claim_job(runner, name, project="Garden"),
    )
    limit = ledger.ClaudeLimit("five_hour", time.time() + 3600)
    ledger.wait_for_limit(runner, run_id, "Limit reached", limit)
    answer = ask(factory, logins)
    assert answer.startswith("Waiting for your 5 hour Claude limit until ")
    assert answer.count("\n") == 1

    ledger.hold_runner_name(runner, name)
    assert ask(factory, logins) == "Already running.\n"
