import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import ledger
from factory.config import AgentSettings
from factory.planning import hold_conversation

GOAL = {
    "kind": "goal",
    "name": "Know where things stand",
    "reason": "Asked for",
    "body": {"text": "Within a minute"},
    "part_of": {"kind": "workstream", "name": "Factory"},
    "built_on": [],
}
STORY = {
    "kind": "story",
    "name": "Show what is waiting",
    "reason": "First step",
    "body": {"criteria": ["Shown"], "demoable": True, "before": "a", "after": "b"},
    "part_of": None,
    "built_on": [],
}


def reply(*proposals, say="Here you go"):
    answer = {"say": say, "proposals": list(proposals), "session": "session-1"}
    return {"say": [{"usage": {"input_tokens": 5}}, {"answer": answer}]}


@pytest.fixture
def plan(tmp_path, runner, agent, owner):
    """Hold a conversation with a scripted planner and return what was shown."""
    ledger.register_entity(owner, "workstream", "Factory")
    stand_in = Path(__file__).with_name("stand_in_agent.py")
    settings = AgentSettings(
        tool="stand-in",
        model="none",
        billing="subscription",
        sign_in="CLAUDE_CODE_OAUTH_TOKEN",
        command=[sys.executable, str(stand_in), str(tmp_path)],
        time_limit_seconds=30,
        cost_cap_usd=Decimal(1),
        can_change=[],
        cannot_change=[],
    )
    config = SimpleNamespace(
        agents={"planner": settings},
        agent_user="",
        repository=tmp_path,
        worktrees=tmp_path / "worktrees",
        settings_file="",
    )

    def hold(messages, replies):
        (tmp_path / "script.json").write_text(json.dumps({"planning": replies}))
        shown = []
        waiting = iter(messages)
        hold_conversation(
            runner, agent, config, "Factory", lambda: next(waiting, None), shown.append
        )
        return shown

    hold.folder = tmp_path
    return hold


def read_tasks(plan):
    lines = (plan.folder / "tasks.jsonl").read_text().splitlines()
    return [json.loads(line)["task"] for line in lines]


def test_a_conversation_ends_in_a_proposal_signed_by_the_planner(plan, owner):
    shown = plan(["I get lost", "Yes"], [reply(say="A page?"), reply(GOAL)])

    assert shown[0] == "A page?"
    assert "waiting for your approval" in shown[-1]
    row = owner.execute(
        "select author.name, proposal.state, run.outcome, run.input_tokens, "
        "subject.name from factory.proposal "
        "join factory.entity author on author.id = proposal.proposed_by_id "
        "join factory.run on run.id = proposal.run_id "
        "join factory.entity subject on subject.id = run.subject_id"
    ).fetchall()
    assert row == [("planner", "pending", "succeeded", 5, "Factory")]
    first, second = read_tasks(plan)
    assert first["session"] is None
    assert (second["session"], second["message"]) == ("session-1", "Yes")


def test_a_refused_proposal_is_explained_to_the_planner(plan):
    orphan = GOAL | {"part_of": {"kind": "goal", "name": "Missing"}}
    vague = STORY | {"body": {"text": "Do something"}}
    shown = plan(["Go", "Again"], [reply(orphan, vague), reply()])

    refusals = read_tasks(plan)[1]["proposal_results"]
    assert "no goal named" in refusals[0]
    for part in ("before", "after", "demoable", "criteria"):
        assert f"{part} must be" in refusals[1]
    assert shown[1:3] == refusals


@pytest.mark.usefixtures("story_id")
def test_only_one_story_is_planned_at_a_time(plan):
    shown = plan(["Next"], [reply(STORY)])

    assert "Store a proposal must be finished first" in shown[-1]


def test_a_planner_that_fails_says_so(plan, owner):
    shown = plan(["Hello"], [{"say": [{"answer": {"say": "Hi"}}]}])

    assert "The planner failed" in shown[-1]
    outcome = owner.execute("select outcome from factory.run").fetchone()
    assert outcome == ("failed",)


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_stopping_between_turns_loses_no_cost(plan, owner, stop):
    def messages():
        yield "I get lost"
        raise stop

    with pytest.raises(stop):
        plan(messages(), [reply(GOAL)])

    rows = owner.execute("select spent_on from factory.run_cost").fetchall()
    assert rows == [("planning",)]


def test_stopping_during_a_turn_counts_as_lost(plan, owner, monkeypatch):
    def stop(*_):
        raise SystemExit

    monkeypatch.setattr("factory.planning.run_agent", stop)
    with pytest.raises(SystemExit):
        plan(["I get lost"], [reply()])

    rows = owner.execute("select spent_on from factory.run_cost").fetchall()
    assert rows == [("lost",)]
