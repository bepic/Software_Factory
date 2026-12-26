import psycopg
import pytest
from psycopg.rows import dict_row

from factory import ledger
from factory.ledger import Draft


def decision(text, **details):
    return Draft("decision", "Language", {"text": text}, "We need one", **details)


def read_version(connection, version_id):
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "select * from factory.entity_version where id = %s", [version_id]
        ).fetchone()


def test_agent_proposal_is_pending_and_signed_by_the_agent(
    agent, owner, planning_run_id, architect_id
):
    proposal_id = ledger.propose(agent, planning_run_id, decision("Python"))

    row = owner.execute(
        "select state, proposed_by_id, run_id from factory.proposal where id = %s",
        [proposal_id],
    ).fetchone()
    assert row == ("pending", architect_id, planning_run_id)


def test_approval_creates_a_version_with_its_origin(
    agent, owner, planning_run_id, architect_id, person_id
):
    proposal_id = ledger.propose(agent, planning_run_id, decision("Python"))

    version = read_version(
        owner, ledger.approve_proposal(owner, proposal_id, person_id)
    )

    assert version["number"] == 1
    assert version["body"] == {"text": "Python"}
    assert version["made_by_id"] == architect_id
    assert version["approved_by_id"] == person_id
    assert version["proposal_id"] == proposal_id


def test_changing_a_decision_keeps_the_old_version(owner, person_id):
    first = ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, decision("Python")), person_id
    )
    second = ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, decision("Go")), person_id
    )

    assert read_version(owner, first)["body"] == {"text": "Python"}
    changed = read_version(owner, second)
    assert changed["number"] == 2
    assert changed["replaces_version_id"] == first


def test_rejection_creates_no_version(owner, person_id):
    proposal_id = ledger.propose_as_person(owner, person_id, decision("Cobol"))

    ledger.reject_proposal(owner, proposal_id, person_id, "No")

    state = owner.execute("select state, decision_reason from factory.proposal")
    assert state.fetchone() == ("rejected", "No")
    versions = owner.execute("select count(*) from factory.entity_version")
    assert versions.fetchone() == (0,)


def test_a_proposal_is_decided_only_once(owner, person_id):
    proposal_id = ledger.propose_as_person(owner, person_id, decision("Python"))
    ledger.approve_proposal(owner, proposal_id, person_id)

    with pytest.raises(psycopg.errors.RaiseException, match="already approved"):
        ledger.reject_proposal(owner, proposal_id, person_id, "Changed my mind")


@pytest.mark.parametrize("already_exists", [False, True])
def test_an_outdated_proposal_cannot_overwrite_a_newer_version(
    owner, person_id, already_exists
):
    if already_exists:
        original = ledger.propose_as_person(owner, person_id, decision("Python"))
        ledger.approve_proposal(owner, original, person_id)
    outdated = ledger.propose_as_person(owner, person_id, decision("Rust"))
    newer = ledger.propose_as_person(owner, person_id, decision("Go"))
    ledger.approve_proposal(owner, newer, person_id)

    with pytest.raises(psycopg.errors.RaiseException, match="after this proposal"):
        ledger.approve_proposal(owner, outdated, person_id)


def test_sources_and_parent_become_links(owner, person_id):
    source = ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, decision("Python")), person_id
    )
    project_id = ledger.register_entity(owner, "project", "Factory")
    linter = Draft(
        "decision",
        "Linter",
        {"text": "ruff"},
        "Fits Python",
        source_version_ids=[source],
        part_of_id=project_id,
    )
    version = ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, linter), person_id
    )

    links = owner.execute(
        "select kind, to_version_id from factory.link "
        "where from_version_id = %s order by kind",
        [version],
    ).fetchall()
    assert links == [("built_on", source), ("part_of", None)]


def test_a_change_without_a_parent_keeps_the_old_parent(owner, person_id):
    project_id = ledger.register_entity(owner, "project", "Factory")
    for draft in (decision("Python", part_of_id=project_id), decision("Go")):
        latest = ledger.approve_proposal(
            owner, ledger.propose_as_person(owner, person_id, draft), person_id
        )

    parent = owner.execute(
        "select to_entity_id from factory.link where from_version_id = %s", [latest]
    )
    assert parent.fetchone() == (project_id,)


def test_an_incomplete_story_is_refused(owner, person_id):
    draft = Draft("story", "No criteria", {"criteria": []}, "Too vague")

    with pytest.raises(psycopg.errors.CheckViolation, match="story_is_complete"):
        ledger.propose_as_person(owner, person_id, draft)


def test_history_cannot_be_rewritten(owner, person_id, test_ledger):
    proposal_id = ledger.propose_as_person(owner, person_id, decision("Python"))
    ledger.approve_proposal(owner, proposal_id, person_id)

    with psycopg.connect(test_ledger.admin_address) as admin:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            admin.execute("delete from factory.entity_version")
