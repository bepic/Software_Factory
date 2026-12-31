from decimal import Decimal

import psycopg
import pytest

from factory import ledger
from factory.ledger import NextJob, Result, Usage


def test_approving_a_story_queues_its_first_job(runner, story_id):
    job_id = ledger.claim_job(runner, "session one")

    context = ledger.read_job_context(runner, job_id)
    assert context["story_id"] == story_id
    assert context["stage"] == "architecture_check"
    assert context["story"]["criteria"] == ["A proposal is stored as pending"]


@pytest.mark.usefixtures("story_id")
def test_a_job_is_claimed_only_once(logins, runner):
    with ledger.connect(logins.runner) as other_runner:
        # The first claim stays uncommitted, as if both ran at the same moment.
        with runner.transaction():
            assert ledger.claim_job(runner, "session one") is not None
            assert ledger.claim_job(other_runner, "session two") is None
        assert ledger.claim_job(other_runner, "session two") is None


@pytest.mark.usefixtures("story_id")
def test_a_result_closes_the_job_and_queues_the_next(runner):
    job_id = ledger.claim_job(runner, "session one")

    next_id = ledger.record_result(
        runner,
        job_id,
        Result("failed", "Two tests failed", next_job=NextJob("building", 1)),
        run_id=None,
    )

    events = runner.execute(
        "select from_state, to_state, verdict_id is not null "
        "from factory.job_event where job_id = %s order by id",
        [job_id],
    ).fetchall()
    assert events == [
        (None, "queued", False),
        ("queued", "claimed", False),
        ("claimed", "failed", True),
    ]
    assert ledger.claim_job(runner, "session two") == next_id
    context = ledger.read_job_context(runner, next_id)
    assert (context["stage"], context["fix_round"]) == ("building", 1)
    assert context["verdicts"][0]["reason"] == "Two tests failed"


@pytest.mark.usefixtures("story_id")
def test_a_result_that_cannot_queue_its_next_job_changes_nothing(runner):
    job_id = ledger.claim_job(runner, "session one")

    with pytest.raises(psycopg.errors.CheckViolation):
        ledger.record_result(
            runner,
            job_id,
            Result("passed", "Fine", next_job=NextJob("no such stage", 0)),
            run_id=None,
        )

    state = runner.execute("select state from factory.job where id = %s", [job_id])
    assert state.fetchone() == ("claimed",)


@pytest.mark.usefixtures("story_id")
def test_a_result_is_recorded_only_once(runner):
    job_id = ledger.claim_job(runner, "session one")
    ledger.record_result(runner, job_id, Result("passed", "Fine"), run_id=None)

    with pytest.raises(psycopg.errors.RaiseException, match="is not claimed"):
        ledger.record_result(runner, job_id, Result("passed", "Fine"), run_id=None)


def test_a_run_stores_its_usage_and_notes(runner, agent, story_id, architect_id):
    job_id = ledger.claim_job(runner, "session one")
    run_id = ledger.start_run(
        runner,
        agent_id=architect_id,
        subject_id=story_id,
        stage="architecture_check",
        job_id=job_id,
        tool="opencode",
        model="test-model",
        billing="token_billed",
    )
    ledger.write_note(agent, run_id, story_id, "No conflicts")
    usage = Usage(
        input_tokens=1200, output_tokens=80, charged_cost_usd=Decimal("0.0125")
    )
    ledger.record_usage(runner, run_id, usage)
    ledger.finish_run(runner, run_id, "succeeded")

    stored = runner.execute(
        "select outcome, input_tokens, cache_read_tokens, charged_cost_usd "
        "from factory.run where id = %s",
        [run_id],
    ).fetchone()
    assert stored == ("succeeded", 1200, None, Decimal("0.0125"))
    context = ledger.read_job_context(agent, job_id)
    assert context["notes"] == [{"agent": "architect", "body": "No conflicts"}]


def test_a_subscription_run_cannot_record_a_charge(runner, planning_run_id):
    with pytest.raises(psycopg.errors.CheckViolation):
        ledger.record_usage(runner, planning_run_id, Usage(charged_cost_usd=Decimal(1)))


def test_a_finished_run_cannot_propose(runner, agent, planning_run_id):
    ledger.finish_run(runner, planning_run_id, "killed")
    draft = ledger.Draft("decision", "Late", {"text": "Too late"}, "Late")

    with pytest.raises(psycopg.errors.RaiseException, match="is not running"):
        ledger.propose(agent, planning_run_id, draft)


@pytest.mark.usefixtures("story_id")
@pytest.mark.parametrize(
    ("approved", "next_stage"), [(True, "merging"), (False, "building")]
)
def test_the_owners_answer_decides_the_next_stage(
    runner, owner, person_id, approved, next_stage
):
    job_id = ledger.claim_job(runner, "session one")
    waiting = Result(
        "waiting_on_owner",
        "Ready to demo",
        stage_if_approved="merging",
        stage_if_declined="building",
    )
    ledger.record_result(runner, job_id, waiting, run_id=None)
    assert ledger.claim_job(runner, "session one") is None

    next_id = ledger.answer_job(owner, job_id, person_id, approved, "I looked at it")

    context = ledger.read_job_context(runner, next_id)
    assert context["stage"] == next_stage
    assert context["verdicts"][-1]["from_owner"]
    assert context["verdicts"][-1]["reason"] == "I looked at it"


def approve_row(owner, person_id, *names):
    body = {"criteria": ["a"], "demoable": False, "before": "b", "after": "c"}
    drafts = [ledger.Draft("story", name, body, "Test") for name in names]
    items = [f"p{ledger.propose_as_person(owner, person_id, d)}" for d in drafts]
    ledger.approve_row(owner, items, person_id)


def test_a_begun_story_goes_on_when_the_one_before_it_is_flagged(
    owner, runner, person_id
):
    """A mismatch that is found late stops a story that is already being built."""
    approve_row(owner, person_id, "First", "Second")
    ledger.record_result(
        runner, ledger.claim_job(runner, "me"), Result("passed", "Merged"), run_id=None
    )
    begun = Result("passed", "Fine", next_job=NextJob("test_writing", 0))
    next_id = ledger.record_result(
        runner, ledger.claim_job(runner, "me"), begun, run_id=None
    )
    first_id = ledger.find_entity(owner, "story", "First")
    ledger.record_drift(runner, [{"story_id": first_id, "detail": "It has moved"}])

    assert ledger.claim_job(runner, "me") == next_id


def test_an_interrupted_job_is_claimed_again_before_an_older_one(
    owner, runner, person_id
):
    """An answer frees an older story in a row, which then runs into the same limit."""
    approve_row(owner, person_id, "First", "Second")
    stopped = Result("waiting_on_owner", "Which one?", stage_if_approved="building")
    stopped_id = ledger.claim_job(runner, "me")
    ledger.record_result(runner, stopped_id, stopped, run_id=None)
    body = {"criteria": ["a"], "demoable": False, "before": "b", "after": "c"}
    outside = ledger.Draft("story", "Outside", body, "Test")
    ledger.approve_proposal(
        owner, ledger.propose_as_person(owner, person_id, outside), person_id
    )
    outside_id = ledger.claim_job(runner, "me")
    ledger.answer_job(owner, stopped_id, person_id, False, "No")
    ledger.requeue_interrupted_jobs(runner, "me")

    assert ledger.claim_job(runner, "me", outside_id) == outside_id


def test_a_job_context_includes_the_goal_above_the_story(owner, runner, person_id):
    parent_id = None
    bodies = {
        "goal": {"text": "See everything in a minute"},
        "epic": {"text": "Track decisions"},
        "story": {"criteria": ["a"], "demoable": False, "before": "b", "after": "c"},
    }
    for kind, body in bodies.items():
        draft = ledger.Draft(kind, f"The {kind}", body, "Test", part_of_id=parent_id)
        proposal_id = ledger.propose_as_person(owner, person_id, draft)
        ledger.approve_proposal(owner, proposal_id, person_id)
        parent_id = ledger.find_entity(owner, kind, f"The {kind}")

    context = ledger.read_job_context(runner, ledger.claim_job(runner, "session one"))

    assert [(parent["kind"], parent["body"]) for parent in context["part_of"]] == [
        ("epic", bodies["epic"]),
        ("goal", bodies["goal"]),
    ]
