"""The test writer can run the factory's check of new tests before it answers.

Real stories run here with stand-in agents. The test writer runs the real command in its
own folder, during its step. As in the factory's own repository, the settings are in the
project's factory.toml, and they are also the file that the factory is started with.
"""

import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from project import NEW_TEST, run_command, say, write_settings

from factory.workspace import run_git

COMMAND = Path(sys.executable).with_name("factory-check-new-tests")
NO_PROBLEMS = "No problems found. The factory checks again after you answer."
PASSES_ALREADY = "already passes. That is right only if it did so before your change."
NEW = "tests/acceptance/test_add.py"
OLD = "tests/acceptance/test_old.py"
# Its name begins like that of the older file.
LOOSE = "tests/acceptance/test_old_too.py"
OLD_TEST = """def test_old():
    assert True


class TestOld:
    def test_inside(self):
        assert True
"""
LOOSE_TEST = "def test_loose():\n    assert True\n"
SEVERAL_PROBLEMS = {
    NEW: NEW_TEST,
    LOOSE: LOOSE_TEST + "\n\n",
    "tests/acceptance/test_wrong.py": (
        "import calculator\n\n\n"
        "def test_wrong():\n    assert calculator.add(1, 1) == 2\n"
    ),
}
# Ends the test tool itself, so that there is no report to read.
NO_REPORT = {NEW: "import os\n\nos._exit(3)\n"}
SHOW_LEDGER = """import sys

import psycopg

with psycopg.connect(sys.argv[1]) as ledger:
    names = ledger.execute(
        "select tablename from pg_tables where schemaname = 'factory' order by 1"
    ).fetchall()
    for (name,) in names:
        print(name, ledger.execute(f"select * from factory.{name}").fetchall())
"""


def check(name):
    """Run the command as the test writer, and keep its output and exit code."""
    return f'"{COMMAND}" > ../../{name}.txt 2>&1; echo "\n$?" >> ../../{name}.txt'


def read_check(story, name):
    output, code = (story.folder / f"{name}.txt").read_text().rstrip().rsplit("\n", 1)
    return output.strip(), int(code)


def run_story(story, logins, turns, older_files=None):
    """Run a story in a project that has its settings and maybe older tests."""
    for path, text in (older_files or {}).items():
        (story.repository / path).parent.mkdir(parents=True, exist_ok=True)
        (story.repository / path).write_text(text)
    # The factory's own settings name another user, whose rights only root can take.
    settings = replace(story.config, agent_user="nobody")
    write_settings(story.repository / "factory.toml", settings)
    run_git(story.repository, "add", "--all")
    run_git(story.repository, "commit", "--quiet", "--message", "Settings")
    story.write_script(test_writing=turns)
    result = run_command(story, logins, "run")
    assert result.returncode == 0, result.stderr


def list_refusals(story):
    """Return the problems of each refusal by the factory."""
    verdicts = story.read("select evidence from factory.verdict order by id")
    return [
        verdict["evidence"]["problems"]
        for verdict in verdicts
        if "problems" in verdict["evidence"]
    ]


def simplify(text):
    """Leave out line breaks, and the folder of a report, which is new each time."""
    return " ".join(re.sub(r"/\S*/report\.xml", "report.xml", text).split())


def assert_problems(output, problems):
    header, _, listed = output.partition("\n")
    assert re.fullmatch(rf"{len(problems)} problems?:", header), output
    assert simplify(listed) == simplify("\n".join(f"- {each}" for each in problems))


@pytest.mark.parametrize(
    ("files", "count"),
    [({}, 1), (NO_REPORT, 1), (SEVERAL_PROBLEMS, 4)],
    ids=["no test", "no report", "several problems"],
)
def test_it_prints_the_problems_that_the_factory_finds(story, logins, files, count):
    """It has rules or tools of its own, or misses files from an earlier refusal."""
    house_rule = ["sh", "-c", "echo A house rule is broken; exit 1"]
    story.change_command("lint", house_rule)
    # The second test writer changes nothing, so it only has the refused files.
    turns = [{"write": files, "shell": check("first")}, {"shell": check("second")}]
    run_story(story, logins, turns)

    refusals = list_refusals(story)
    assert [len(problems) for problems in refusals] == [count, count]
    for name, problems in zip(("first", "second"), refusals, strict=True):
        output, code = read_check(story, name)
        assert_problems(output, problems)
        assert code != 0
    if not files:
        assert refusals[0] == ["No test was written"]


def test_a_passing_test_in_an_older_file_is_only_pointed_out(story, logins):
    """An older test counts as a problem, or a new file is taken for an older one."""
    write = {OLD: f"{NEW_TEST}\n\n{OLD_TEST}", LOOSE: LOOSE_TEST}
    steps = f"{check('with_loose')}; rm {LOOSE}; {check('without')}"
    turn = {"write": write, "shell": steps} | say("ask_owner")
    run_story(story, logins, [turn], {OLD: OLD_TEST})

    output, code = read_check(story, "with_loose")
    assert re.search(r"^1 problems?:$", output, re.MULTILINE), output
    assert "test_loose is passed before the build" in output
    assert f"test_loose {PASSES_ALREADY}" not in output
    assert code != 0

    output, code = read_check(story, "without")
    pointed_out = [line for line in output.splitlines() if "already passes" in line]
    assert len(pointed_out) == 2, output
    for name in ("test_old", "test_inside"):
        assert any(line.endswith(f"{name} {PASSES_ALREADY}") for line in pointed_out)
    assert NO_PROBLEMS in output.splitlines()
    assert code == 0


def read_files(folder):
    """Read all files but those that test tools leave and git ignores."""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and not {"__pycache__", ".ruff_cache"} & set(path.parts)
    }


def test_it_leaves_no_trace_and_needs_no_right_to_change_git(
    story, logins, test_ledger
):
    """It stages, commits or resets files, which the test writer's user can't do."""
    show_ledger = story.folder / "show_ledger.py"
    show_ledger.write_text(SHOW_LEDGER)

    def look(name):
        return (
            f"cp -R . ../../{name}; git status --porcelain > ../../{name}_git.txt; "
            f'"{sys.executable}" "{show_ledger}" "{test_ledger.admin_address}" '
            f"> ../../{name}_ledger.txt"
        )

    steps = [
        # In the container, the project's git folder belongs to the runner.
        "chmod -R a-w ../../project/.git",
        look("before"),
        # With every login, so that a wish to record something would succeed.
        f"export FACTORY_RUNNER_URL='{logins.runner}'",
        f"export FACTORY_OWNER_URL='{logins.owner}' FACTORY_AGENT_URL='{logins.agent}'",
        check("printed"),
        look("after"),
        "chmod -R u+w ../../project/.git",
    ]
    write = {OLD: f"{NEW_TEST}\n\n{OLD_TEST}", NEW: NEW_TEST}
    turn = {"write": write, "shell": "\n".join(steps)} | say("ask_owner")
    run_story(story, logins, [turn], {OLD: OLD_TEST})

    output, code = read_check(story, "printed")
    assert NO_PROBLEMS in output.splitlines()
    assert code == 0
    assert read_files(story.folder / "after") == read_files(story.folder / "before")
    for kind in ("git", "ledger"):
        before = (story.folder / f"before_{kind}.txt").read_text()
        assert before, f"Nothing was seen of the {kind}"
        assert (story.folder / f"after_{kind}.txt").read_text() == before


def test_the_factory_still_refuses_what_the_command_did_not_see(story, logins):
    """The factory trusts the command's result and leaves out its own check."""
    add_loose = f"cp ../../loose.py {LOOSE}"
    (story.folder / "loose.py").write_text(LOOSE_TEST)
    turn = {"write": {NEW: NEW_TEST}, "shell": f"{check('printed')}; {add_loose}"}
    run_story(story, logins, [turn])

    assert read_check(story, "printed") == (NO_PROBLEMS, 0)
    assert story.list_stages()[1] == ("test_writing", 0, "failed")
    [problem] = list_refusals(story)[0]
    assert "test_loose is passed before the build" in problem


def test_the_design_says_that_the_factory_decides():
    """The design leaves open whether the command's result counts."""
    design = Path(__file__).parents[2] / "docs" / "v1.md"
    paragraphs = [" ".join(text.split()) for text in design.read_text().split("\n\n")]
    about = " ".join(text for text in paragraphs if COMMAND.name in text)
    assert "only a help" in about
    assert "the factory decides" in about.lower()
