import json

import pytest
from project import ADD, run_command, say

from factory import ledger
from factory.examples import check_examples
from factory.ledger import Draft
from factory.status_page import write_status_page
from factory.workspace import run_git

SECRET = "Adding two and two gives four"
GOOD_TEST = (
    "import calculator\n\n\ndef test_it():\n    assert calculator.add(2, 2) == 4\n"
)


@pytest.fixture
def epic(factory):
    draft = Draft("epic", "Sums", {"text": "Do sums"}, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    ledger.decide(factory.owner, f"p{proposal_id}", factory.person_id, True)
    epic_id = ledger.find_entity(factory.owner, "epic", "Sums")
    factory.example_id = ledger.add_example_outcome(
        factory.owner, epic_id, factory.person_id, SECRET
    )
    return factory


def check(factory, *turns):
    path = f"tests/examples/test_example_{factory.example_id}.py"
    script = [
        turn if "say" in turn else {"write": {path: turn["test"]}} for turn in turns
    ]
    # The stand-in finds no stage in this task, so it uses this list.
    (factory.folder / "script.json").write_text(json.dumps({"planning": script}))
    shown = []
    check_examples(factory.runner, factory.config, "Sums", shown.append)
    return shown


def read_example(factory):
    return factory.read("select * from factory.example_outcome")[0]


def test_an_example_becomes_a_confirmed_test_that_judges_the_code(epic):
    assert "ready for you to confirm" in check(epic, {"test": GOOD_TEST})[0]
    assert "waiting for you" in check(epic)[0]
    ledger.decide(epic.owner, f"e{epic.example_id}", epic.person_id, True)

    assert "FAILED" in check(epic)[0]
    assert "add" in read_example(epic)["result"]

    (epic.repository / "calculator.py").write_text(ADD)
    run_git(epic.repository, "commit", "--quiet", "--all", "--message", "Add")
    assert "passed" in check(epic)[0]


def test_a_refused_test_is_written_again_with_the_reason(epic):
    check(epic, {"test": "assert False\n"})
    ledger.decide(epic.owner, f"e{epic.example_id}", epic.person_id, False, "Too vague")

    # The stand-in counts turns across runs, and its first is already used.
    check(epic, {"test": ""}, {"test": GOOD_TEST})

    assert epic.list_tasks("planning")[1]["task"]["refusal_reason"] == "Too vague"
    assert read_example(epic)["test"] == GOOD_TEST


def test_an_examiner_that_gives_up_leaves_no_test(epic):
    shown = check(epic, say("ask_owner", "Can't be tested"))

    assert "Can't be tested" in shown[0]
    assert read_example(epic)["test"] is None


def test_nothing_about_an_example_reaches_the_other_agents(epic, agent):
    check(epic, {"test": GOOD_TEST})
    ledger.decide(epic.owner, f"e{epic.example_id}", epic.person_id, True)
    check(epic)
    write_status_page(epic.runner, epic.config.status_page)

    page = epic.config.status_page.read_text()
    assert SECRET not in page and "calculator.add" not in page
    assert list(epic.config.worktrees.iterdir()) == []
    assert run_git(epic.repository, "branch", "--list", "examples-*") == ""
    for table in ("verdict", "run", "note", "job"):
        rows = agent.execute(f"select * from factory.{table}").fetchall()
        assert SECRET not in str(rows)


def test_the_owner_can_add_and_read_examples_from_the_command_line(epic, logins):
    added = run_command(epic, logins, "add-example", "Sums", "Zero changes nothing")
    item = added.stdout.split()[-1]
    path = f"tests/examples/test_example_{item[1:]}.py"
    script = {"planning": [{"write": {path: GOOD_TEST}}] * 2}
    (epic.folder / "script.json").write_text(json.dumps(script))

    checked = run_command(epic, logins, "check-examples", "Sums")
    assert checked.returncode == 0, checked.stderr

    assert "Zero changes nothing" in run_command(epic, logins, "show", item).stdout
    assert run_command(epic, logins, "check-examples", "Nope").returncode == 1
