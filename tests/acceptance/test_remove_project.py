"""`factory remove-project` takes back a project that was never used."""

import pytest
from added_projects import (
    add_well,
    assert_refused,
    read_sorted_ledger,
    remember,
    run_as_owner,
)
from second_project import add_story_to, propose_for

from factory import ledger

HAS_WORK = (
    '"Garden" has work in the ledger, so it stays. While you plan nothing for it, '
    "nothing runs for it."
)
FACTORY_STAYS = "The project Factory can't be removed."


def flag_repository(factory, project, problem):
    """Record this problem with the project's repo. An older one is resolved."""
    detail = f'The repo of "{project}" can\'t be used yet. {problem}'
    flag = {"story_id": None, "detail": detail}
    ledger.record_drift(factory.runner, [flag], project)


def test_an_unused_project_goes_without_a_trace(factory, logins, test_ledger):
    """Something of it stays, another project loses rows, or the name stays taken."""
    remember(factory)
    add_well(factory, logins, "Allotment")
    remember(factory, "Allotment", "b")
    for project in ("Factory", "Allotment"):
        flag_repository(factory, project, "It lacks: docs/. Add them to main.")
    before = read_sorted_ledger(test_ledger.admin_address)
    add_well(factory, logins, "Garden")
    remember(factory, "Garden", "c")
    # The second problem resolves the first, whose note stays in the ledger.
    flag_repository(factory, "Garden", "It lacks: src/. Add them to main.")
    flag_repository(factory, "Garden", "It lacks: docs/. Add them to main.")

    result = run_as_owner(factory, logins, "remove-project", "Garden")

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        'Removed "Garden". Now delete its folder in ../software-factory-projects.\n'
    )
    assert read_sorted_ledger(test_ledger.admin_address) == before
    add_well(factory, logins, "Garden")


def leave_approved_work(factory):
    add_story_to(factory, "Garden", "Plant roses")


def leave_waiting_proposal(factory):
    propose_for(factory, "Garden", "Plant roses")


def leave_declined_proposal(factory):
    item = propose_for(factory, "Garden", "Plant roses")
    ledger.decide(factory.owner, item, factory.person_id, False, "No roses")


def leave_planning_talk(factory):
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.owner, "agent", "planner"),
        subject_id=ledger.find_entity(factory.owner, "workstream", "Garden"),
        stage="planning",
        tool="claude",
        model="test-model",
        billing="subscription",
    )
    ledger.finish_run(factory.runner, run_id, "succeeded")


@pytest.mark.parametrize(
    "leave",
    [
        leave_approved_work,
        leave_waiting_proposal,
        leave_declined_proposal,
        leave_planning_talk,
    ],
)
def test_a_project_with_work_stays(factory, logins, test_ledger, leave):
    """The history or the cost of a used project is deleted."""
    remember(factory)
    add_well(factory, logins, "Garden")
    leave(factory)
    before = read_sorted_ledger(test_ledger.admin_address)

    result = run_as_owner(factory, logins, "remove-project", "Garden")

    assert_refused(result, HAS_WORK)
    assert read_sorted_ledger(test_ledger.admin_address) == before


@pytest.mark.parametrize("has_work", [False, True], ids=["unused", "with work"])
def test_factory_itself_always_stays(factory, logins, test_ledger, has_work):
    """An unused Factory is removed, or the owner is told to just leave it unused."""
    if has_work:
        add_story_to(factory, "Factory", "Near story")
    before = read_sorted_ledger(test_ledger.admin_address)

    result = run_as_owner(factory, logins, "remove-project", "Factory")

    assert_refused(result, FACTORY_STAYS)
    assert read_sorted_ledger(test_ledger.admin_address) == before
