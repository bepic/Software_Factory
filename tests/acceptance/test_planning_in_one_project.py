"""Planning, hidden examples and rows stay in the project that they are for."""

import json
import sys

import pytest
from second_project import add_story_to, propose_for
from story_rows import describe
from test_row_command import assert_refused
from test_story_explains_itself import NEW_BODY
from two_projects import WORKSTREAMS, TwoProjects

from factory import ledger

OTHER = {"Factory": "Garden", "Garden": "Factory"}
# Every name and text of a project's work has its word.
WORDS = {"Factory": "Near", "Garden": "Far"}


@pytest.fixture
def projects(factory, logins, test_ledger):
    return TwoProjects(factory, logins, test_ledger.admin_address)


def reply(*proposals):
    answer = {"say": "Here", "proposals": list(proposals), "session": "session-1"}
    return {"say": [{"answer": answer}]}


def describe_story(name):
    return {
        "kind": "story",
        "name": name,
        "reason": "Asked for",
        "body": NEW_BODY,
        "part_of": None,
        "built_on": [],
    }


@pytest.mark.parametrize("project", OTHER)
@pytest.mark.parametrize("command", ["plan", "check-examples"])
def test_an_agent_is_not_started_for_the_wrong_project(
    factory, projects, project, command
):
    """An agent reads the wrong repo, or the refusal comes after code was fetched."""
    other = OTHER[project]
    if command == "plan":
        kind, name = "workstream", WORKSTREAMS[other]
    else:
        kind, name = "effort", "Beds"
        epic_id = projects.add(other, "epic", name, {"text": "Why"})
        ledger.add_example_outcome(
            factory.owner, epic_id, factory.person_id, "2 + 2 = 4"
        )
    place = projects.find(project)
    fetched = place.folder / "fetched"
    touch = [sys.executable, "-c", f"open({str(fetched)!r}, 'w').close()"]
    place.change_command("fetch", touch)

    result = projects.command(project, command, name, typed="What is next?\n")

    assert result.stderr.strip() == (
        f'The {kind} "{name}" belongs to the project "{other}", '
        f'but this start is for "{project}".'
    )
    assert result.returncode != 0
    assert not (place.folder / "tasks.jsonl").exists(), "An agent was started"
    assert factory.list_runs() == []
    assert not fetched.exists(), "It fetched code"


@pytest.mark.parametrize("project", OTHER)
def test_the_planner_gets_only_the_work_of_its_project(projects, project):
    """The planner reads a name or a text of another project, or misses its own."""
    for owner, word in WORDS.items():
        text = {"text": f"{word} text"}
        projects.add(owner, "goal", f"{word} goal", text)
        projects.add(owner, "decision", f"{word} decision", text)
        story = describe() | {"after": f"{word} text"}
        projects.add(owner, "story", f"{word} story", story)

    projects.plan(project)

    [entry] = projects.find(project).list_tasks("planning")
    task, word = entry["task"], WORDS[project]
    assert [(work["kind"], work["name"]) for work in task["approved"]] == [
        ("goal", f"{word} goal"),
        ("decision", f"{word} decision"),
        ("story", f"{word} story"),
    ]
    assert task["unfinished_stories"] == [f"{word} story"]
    everything = json.dumps(task)
    assert WORDS[OTHER[project]] not in everything
    assert OTHER[project] not in everything


@pytest.mark.parametrize("project", OTHER)
def test_only_a_story_of_the_same_project_stops_a_new_one(factory, projects, project):
    """Work elsewhere stops the next story, or a second one of a project is taken."""
    add_story_to(factory, OTHER[project], "Elsewhere")
    turns = [reply(describe_story(name)) for name in ("Next", "Too early")]
    projects.find(project).write_script(planning=turns)

    shown = projects.plan(project)
    assert 'is waiting for your approval: story "Next"' in shown
    [waiting] = factory.read("select id from factory.proposal where state = 'pending'")
    ledger.approve_proposal(factory.owner, waiting["id"], factory.person_id)

    shown = projects.plan(project)
    assert 'Refused story "Too early": Next must be finished first.' in shown


@pytest.mark.usefixtures("projects")
def test_a_row_takes_no_story_of_another_project(factory, logins):
    """A row opens for Garden, or the stories before the refused one are approved."""
    near = propose_for(factory, "Factory", "Near story")
    far, farther = (
        propose_for(factory, "Garden", name) for name in ("Far story", "Farther story")
    )

    for items in ([near, far], [far, near], [far, farther]):
        assert assert_refused(factory, logins, *items).strip() == (
            f'{far} belongs to the project "Garden". Rows work only in the project '
            f"Factory for now. Approve it alone with: factory approve {far}"
        )
    # The way out that the refusal names.
    ledger.decide(factory.owner, far, factory.person_id, True)
