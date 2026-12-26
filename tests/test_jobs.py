from decimal import Decimal

import psycopg
import pytest

from factory import ledger
from factory.ledger import NextJob, Usage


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
        job_id=job_id,
        result="failed",
        reason="Two tests failed",
        evidence={"failed": 2},
        next_job=NextJob("building", 1),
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
            job_id=job_id,
            result="passed",
            reason="Fine",
            evidence={},
            next_job=NextJob("no such stage", 0),
        )

    state = runner.execute("select state from factory.job where id = %s", [job_id])
    assert state.fetchone() == ("claimed",)


@pytest.mark.usefixtures("story_id")
def test_a_result_is_recorded_only_once(runner):
    job_id = ledger.claim_job(runner, "session one")
    result = dict(job_id=job_id, result="passed", reason="Fine", evidence={})
    ledger.record_result(runner, **result)

    with pytest.raises(psycopg.errors.RaiseException, match="is not claimed"):
        ledger.record_result(runner, **result)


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
    ledger.finish_run(runner, run_id, "succeeded", usage)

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
        ledger.finish_run(
            runner, planning_run_id, "succeeded", Usage(charged_cost_usd=Decimal(1))
        )


def test_a_finished_run_cannot_propose(runner, agent, planning_run_id):
    ledger.finish_run(runner, planning_run_id, "killed", Usage())
    draft = ledger.Draft("decision", "Late", {"text": "Too late"}, "Late")

    with pytest.raises(psycopg.errors.RaiseException, match="is not running"):
        ledger.propose(agent, planning_run_id, draft)
