"""No agent, and no project command, gets a login to the ledger."""

import json
import os
import subprocess
import sys
from dataclasses import fields

import pytest
from project import Factory, write_settings
from test_interruption_documents import ROOT

from factory import ledger
from factory.config import CommandSettings
from factory.examples import check_examples

LOGIN = "FACTORY_AGENT_URL"
RUN_NUMBER = "FACTORY_RUN_ID"
STAGES_WITH_AGENTS = {
    "architecture_check": "architect",
    "test_writing": "test writer",
    "building": "lead",
    "reviewing": "reviewer",
    "architecture_record": "architect",
}
# What each of these tasks held before this story, as the stand-in agent got it.
STORY_TASK = {
    "commit_sha",
    "fix_round",
    "job_id",
    "notes",
    "part_of",
    "stage",
    "story",
    "story_id",
    "story_name",
    "verdicts",
}
# Notes whether a command was started with the login, and then becomes that command.
RECORDER = """import os, sys
with open(sys.argv[1], "a") as file:
    file.write(f"{sys.argv[2]} {'FACTORY_AGENT_URL' in os.environ}\\n")
os.execvp(sys.argv[3], sys.argv[3:])
"""
GOAL = {
    "kind": "goal",
    "name": "Know where things stand",
    "reason": "Asked for",
    "body": {"text": "Within a minute"},
    "part_of": {"kind": "workstream", "name": "Factory"},
    "built_on": [],
}


def add_example(factory):
    draft = ledger.Draft("epic", "Sums", {"text": "Do sums"}, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    ledger.decide(factory.owner, f"p{proposal_id}", factory.person_id, True)
    epic_id = ledger.find_entity(factory.owner, "epic", "Sums")
    ledger.add_example_outcome(factory.owner, epic_id, factory.person_id, "2 + 2 = 4")


@pytest.mark.parametrize("name", [LOGIN, RUN_NUMBER])
def test_no_agent_on_a_story_or_an_example_gets_it(story, logins, monkeypatch, name):
    """One of the agents still gets the login or run number, or gets a thinner task."""
    # The factory that runs this test could have a run number of its own.
    monkeypatch.delenv(RUN_NUMBER, raising=False)
    monkeypatch.setenv(LOGIN, logins.agent)
    story.run()
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")
    add_example(story)
    check_examples(story.runner, story.config, "Sums", lambda _: None)

    received = {}
    for stage, agent in STAGES_WITH_AGENTS.items():
        [entry] = story.list_tasks(stage)
        received[f"{agent} ({stage})"] = entry["environment"]
        assert entry["task"].keys() >= STORY_TASK, agent
        assert logins.agent not in json.dumps(entry["task"]), agent
    # The stand-in finds no stage in the examiner's task, and calls that planning.
    [entry] = story.list_tasks("planning")
    received["examiner"] = entry["environment"]
    assert entry["task"].keys() >= {"example", "write_to", "refusal_reason"}

    assert [agent for agent in received if name in received[agent]] == []


def test_no_command_of_the_project_gets_the_login(story, logins, monkeypatch):
    """Code that an agent wrote reads the login while it is installed or tested."""
    monkeypatch.setenv(LOGIN, logins.agent)
    recorder = story.folder / "recorder.py"
    recorder.write_text(RECORDER)
    seen = story.folder / "seen.txt"
    names = [
        field.name
        for field in fields(CommandSettings)
        if isinstance(getattr(story.config.commands, field.name), list)
    ]
    for name in names:
        command = getattr(story.config.commands, name)
        wrapped = [sys.executable, str(recorder), str(seen), name, *command]
        story.change_command(name, wrapped)
    story.run()
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")

    records = {tuple(line.split()) for line in seen.read_text().splitlines()}
    assert {name for name, _ in records} == set(names)
    assert {name for name, has_login in records if has_login == "True"} == set()


def test_planning_still_works_but_the_planner_gets_no_login(
    test_ledger, tmp_path, monkeypatch
):
    """The factory loses the login it plans with, or passes it on to the planner."""
    logins = test_ledger.logins
    factory = Factory(tmp_path, runner=None, owner=None, person_id=None)
    settings = write_settings(tmp_path / "factory.toml", factory.config)
    monkeypatch.delenv(RUN_NUMBER, raising=False)
    monkeypatch.setenv("FACTORY_ADMIN_URL", test_ledger.admin_address)
    monkeypatch.setenv("FACTORY_OWNER_URL", logins.owner)
    monkeypatch.setenv("FACTORY_RUNNER_URL", logins.runner)
    monkeypatch.setenv(LOGIN, logins.agent)

    def run(*arguments, typed=""):
        result = subprocess.run(
            [sys.executable, "-m", "factory.command", "--config", settings, *arguments],
            env=os.environ,
            input=typed,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    run("migrate")
    run("register", "workstream", "Factory")
    answer = {"say": "Here", "proposals": [GOAL], "session": "session-1"}
    factory.write_script(planning=[{"say": [{"answer": answer}]}])
    shown = run("plan", "Factory", typed="I get lost\n")

    assert "is waiting for your approval" in shown
    with ledger.connect(logins.owner) as owner:
        rows = owner.execute(
            "select author.name, proposal.state from factory.proposal "
            "join factory.entity author on author.id = proposal.proposed_by_id"
        ).fetchall()
    assert rows == [("planner", "pending")]
    [entry] = factory.list_tasks("planning")
    task = entry["task"]
    assert task["message"] == "I get lost"
    assert task.keys() >= {"session", "workstream", "approved", "unfinished_stories"}
    assert logins.agent not in json.dumps(task)
    assert {LOGIN, RUN_NUMBER} & set(entry["environment"]) == set()


def read_paragraphs(path):
    text = (ROOT / path).read_text().lower()
    return [" ".join(paragraph.split()) for paragraph in text.split("\n\n")]


def test_the_design_says_who_uses_the_agent_login():
    """The design doesn't tell that only the factory uses the login, for the planner."""
    needed = ("factory", "login", "planner", "no agent")
    assert any(
        all(word in paragraph for word in needed)
        for paragraph in read_paragraphs("docs/v1.md")
    ), f"No paragraph has all of these words: {needed}"


@pytest.mark.parametrize("agent", ["Planner", "Architect"])
def test_the_table_of_agents_gives_nobody_the_ledger_to_read(agent):
    """The table still says that this agent reads the ledger itself."""
    lines = (ROOT / "docs/v1.md").read_text().splitlines()
    [row] = [line for line in lines if line.startswith(f"| {agent} |")]
    assert "code and ledger" not in row
    assert "read the ledger" not in row.lower()


def test_the_readme_says_how_agents_get_what_they_need():
    """The README still promises agents a login, or doesn't say what replaces it."""
    paragraphs = read_paragraphs("README.md")
    assert not any("log in to the ledger" in paragraph for paragraph in paragraphs)
    needed = ("agents", "what they need", "task")
    assert any(all(word in paragraph for word in needed) for paragraph in paragraphs), (
        f"No paragraph has all of these words: {needed}"
    )
