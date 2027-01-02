"""A second project has its own settings file, and the factory's fixed locks hold in it.

The real commands run here. As in the container, they start in the folder with
factory.toml.
"""

import json
import os
import re
import subprocess
import sys
import tomllib

import psycopg
import pytest
from project import NEW_TEST, run_command, say, write_settings
from psycopg import sql
from second_project import GARDEN_CODE, Garden, add_story_to, propose_for
from test_new_tests_command import (
    NEW,
    assert_problems,
    check,
    list_refusals,
    read_check,
)
from test_project_settings_documents import EXAMPLE
from test_row_order import ALL_PASSED, list_story_stages

from factory.workspace import run_git

REMOVED = object()
FORBIDDEN = "Changed files it may not change: "
NO_LIST = 'PLACE: {} must be a list of texts, such as ["src/*"].'
NO_RESULTS = (
    "PLACE: commands.test must contain {report}, so that the factory can read the "
    "results."
)


class GardenWithFile(Garden):
    """Garden with its own settings file.

    Settings that stand in both files have a value in factory.toml that stops a story.
    """

    def __init__(self, first, logins, admin_address) -> None:
        super().__init__(first, logins, admin_address)
        # Only Garden's own file names the project.
        vars(self.config).pop("project")
        self.place = self.folder / "project.toml"
        self.settings = tomllib.loads(EXAMPLE)
        for name in self.settings["commands"]:
            self.settings["commands"][name] = getattr(self.config.commands, name)
            self.change_command(name, ["sh", "-c", "echo From factory.toml; exit 1"])
        for name in self.settings["agents"]:
            self.change_agent(name, can_change=[])
        # The code of the story has two lines. Its tests would be too much.
        object.__setattr__(self.config, "max_changed_lines", 2)
        self.write_script(building=[GARDEN_CODE])

    def change(self, name, value):
        """Change or remove a setting, such as commands.test, in Garden's own file."""
        *tables, last = name.split(".")
        table = self.settings
        for each in tables:
            table = table.setdefault(each, {})
        if value is REMOVED:
            del table[last]
        else:
            table[last] = value

    def save(self):
        self.place.write_text("\n".join(list_toml_lines(self.settings)))

    def command(self, *arguments):
        """Run a command of the owner, with the place of Garden's file."""
        write_settings(self.folder / "factory.toml", self.config)
        with self.environment():
            environment = os.environ | {
                "FACTORY_PROJECT_SETTINGS": str(self.place),
                "FACTORY_OWNER_URL": self.logins.owner,
                "FACTORY_RUNNER_URL": self.logins.runner,
                "FACTORY_AGENT_URL": self.logins.agent,
                "BROWSER": "true",
            }
        return subprocess.run(
            [sys.executable, "-m", "factory.command", *arguments],
            cwd=self.folder,
            env=environment,
            input="What is next?\n",
            capture_output=True,
            text=True,
            check=False,
        )

    def run_to_the_end(self):
        self.save()
        result = self.command("run")
        assert result.returncode == 0, f"The factory did not finish: {result.stderr}"


@pytest.fixture
def garden(factory, logins, test_ledger):
    return GardenWithFile(factory, logins, test_ledger.admin_address)


def list_toml_lines(table, place=""):
    """List the lines of a table, whose lists and texts match JSON's."""
    plain = {name: value for name, value in table.items() if type(value) is not dict}
    lines = [f"{name} = {json.dumps(value)}" for name, value in plain.items()]
    for name in table.keys() - plain.keys():
        lines += [f"[{place}{name}]", *list_toml_lines(table[name], f"{place}{name}.")]
    return lines


def read_ledger(admin_address):
    """Return all rows of all tables."""
    with psycopg.connect(admin_address) as admin:
        names = admin.execute(
            "select tablename from pg_tables where schemaname = 'factory'"
        ).fetchall()
        return {
            name: admin.execute(
                sql.SQL("select * from factory.{}").format(sql.Identifier(name))
            ).fetchall()
            for (name,) in names
        }


def refuse(garden, admin_address, *arguments):
    """Return the words of a command that stops before it does anything."""
    before = read_ledger(admin_address)
    result = garden.command(*arguments)
    assert result.returncode != 0, f"{arguments} was not refused: {result.stdout}"
    assert read_ledger(admin_address) == before, f"{arguments} recorded something"
    assert not (garden.folder / "tasks.jsonl").exists(), "An agent was started"
    return result.stderr.strip()


def test_a_story_is_built_with_the_settings_of_its_project(factory, garden):
    """A command or list still comes from factory.toml, or the other settings are lost.

    Each setting that both files have would stop this story if it came from there.
    """
    add_story_to(factory, "Garden", "Far story")
    garden.run_to_the_end()
    assert list_story_stages(factory, "Far story") == ALL_PASSED


@pytest.mark.parametrize(
    ("agent", "stage"), [("test_writer", "test_writing"), ("lead", "building")]
)
def test_a_project_can_only_add_locks(factory, garden, agent, stage):
    """A project's file opens a lock of factory.toml or a fixed one, or adds none."""
    garden.change_agent(agent, cannot_change=["*conftest.py"])
    garden.change(f"agents.{agent}.can_change", ["*"])
    garden.change(f"agents.{agent}.cannot_change", ["docs/private/*"])
    locked = {
        "tests/acceptance/conftest.py",
        "docs/private/plan.md",
        "STANDARDS.md",
        ".github/workflows/tests.yml",
        ".github/CODEOWNERS",
    }
    allowed = "docs/garden.md"
    write = dict.fromkeys([*locked, allowed], "# Changed\n")
    garden.write_script(**{stage: [{"write": write}, say("ask_owner")]})
    add_story_to(factory, "Garden", "Far story")

    garden.run_to_the_end()

    assert (stage, "failed") in list_story_stages(factory, "Far story")
    reasons = [
        verdict["reason"]
        for verdict in factory.read("select reason from factory.verdict order by id")
        if verdict["reason"].startswith(FORBIDDEN)
    ]
    assert len(reasons) == 1
    assert set(reasons[0].removeprefix(FORBIDDEN).split(", ")) == locked


def test_every_command_that_reads_settings_stops_without_the_file(
    factory, garden, test_ledger
):
    """A command goes on with factory.toml alone, and works for the wrong project."""
    add_story_to(factory, "Garden", "Far story")
    item = propose_for(factory, "Garden", "Farther story")
    for arguments in (
        ["run"],
        ["check-work"],
        ["plan", "Garden"],
        ["status"],
        ["approve", item],
        ["decline", item, "No"],
        ["row", item, item],
        ["change", "j1", "Shorter names"],
        ["check-examples", "Beds"],
    ):
        words = refuse(garden, test_ledger.admin_address, *arguments)
        assert words == (
            f"There is no settings file at {garden.place}. "
            "Create it. README.md shows an example."
        ), arguments


def test_a_file_that_is_not_toml_is_refused(factory, garden, test_ledger):
    """The owner sees a crash, or not in which line the mistake is."""
    add_story_to(factory, "Garden", "Far story")
    text = EXAMPLE.replace("[commands]", "[commands")
    garden.place.write_text(text)
    with pytest.raises(tomllib.TOMLDecodeError) as caught:
        tomllib.loads(text)

    assert refuse(garden, test_ledger.admin_address, "run") == (
        f"{garden.place} can't be read: {caught.value}. Correct it and start again."
    )


@pytest.mark.parametrize(
    ("name", "value", "words"),
    [
        (
            "commands.test",
            REMOVED,
            "PLACE is missing: commands.test. Add it. README.md shows an example.",
        ),
        (
            "commands.merge",
            ["true"],
            "PLACE has settings that a project can't change: commands.merge. "
            "Remove them.",
        ),
        ("agents.lead.can_change", "src/*", NO_LIST.format("agents.lead.can_change")),
        (
            "agents.lead.can_change",
            ["src/*", 3],
            NO_LIST.format("agents.lead.can_change"),
        ),
        (
            "agents.test_writer.cannot_change",
            "docs/*",
            NO_LIST.format("agents.test_writer.cannot_change"),
        ),
        ("uncounted_files", "tests/*", NO_LIST.format("uncounted_files")),
        ("commands.test", "pytest {report}", NO_LIST.format("commands.test")),
        ("commands.test", ["pytest", "--junitxml=report.xml"], NO_RESULTS),
        (
            "project",
            "Factory",
            "PLACE names the project Factory, which uses only factory.toml. "
            "Name another project.",
        ),
        ("project", "Gardn", 'The ledger has no project named "Gardn".'),
    ],
    ids=[
        "missing",
        "not allowed",
        "text as list",
        "number in list",
        "text as locks",
        "text as uncounted files",
        "text as command",
        "no report",
        "project Factory",
        "unknown project",
    ],
)
def test_a_file_with_a_mistake_is_refused(
    factory, garden, test_ledger, name, value, words
):
    """A mistake is let through, costs a fix round or is told in unclear words."""
    add_story_to(factory, "Garden", "Far story")
    add_story_to(factory, "Factory", "Near story")
    garden.change(name, value)
    garden.save()

    refusal = refuse(garden, test_ledger.admin_address, "run")

    assert refusal == words.replace("PLACE", str(garden.place))


@pytest.mark.parametrize(
    ("value", "names", "words"),
    [
        (
            REMOVED,
            {"project", "commands.lint", "agents.lead.cannot_change"},
            r" is missing: (.+)\. Add (?:it|them)\. README\.md shows an example\.",
        ),
        (
            1000,
            {
                "max_changed_lines",
                "commands.time_limit_seconds",
                "agents.lead.cost_cap_usd",
                "agents.reviewer.cost_cap_usd",
            },
            r" has settings that a project can't change: (.+)\. Remove them\.",
        ),
    ],
    ids=["missing", "not allowed"],
)
def test_all_wrong_settings_are_named_at_once(garden, test_ledger, value, names, words):
    """The owner corrects one setting, only to be told about the next one."""
    for name in names:
        garden.change(name, value)
    garden.save()

    refusal = refuse(garden, test_ledger.admin_address, "run")

    found = re.fullmatch(re.escape(str(garden.place)) + words, refusal)
    assert found, refusal
    # The story leaves open if an agent that has no place here is named as a whole.
    whole = "agents.reviewer"
    named = {
        f"{whole}.cost_cap_usd" if name == whole else name
        for name in found[1].split(", ")
    }
    assert named == names


def test_the_test_writers_check_finds_the_settings_of_each_project(
    factory, garden, logins
):
    """The check fails in Garden, or no longer reads the story's folder in Factory."""
    turn = {"write": {NEW: NEW_TEST}, "shell": check("printed")}
    script = {"test_writing": [turn, say("ask_owner")]}
    rule = ["sh", "-c", "echo A rule of Garden is broken; exit 1"]
    garden.change("commands.lint", rule)
    garden.write_script(**script)
    add_story_to(factory, "Garden", "Far story")

    garden.run_to_the_end()

    stages = [("architecture_check", "passed"), ("test_writing", "failed")]
    assert list_story_stages(factory, "Far story")[:2] == stages
    [problems] = list_refusals(factory)[:1]
    output, code = read_check(garden, "printed")
    assert_problems(output, problems)
    assert "A rule of Garden is broken" in output
    assert code != 0

    # Here only the file in the story's folder has the rule.
    started_with = factory.config.commands.lint
    factory.change_command("lint", ["sh", "-c", "echo A rule in the folder; exit 1"])
    write_settings(factory.repository / "factory.toml", factory.config)
    factory.change_command("lint", started_with)
    run_git(factory.repository, "add", "--all")
    run_git(factory.repository, "commit", "--quiet", "--message", "Settings")
    factory.write_script(**script)
    add_story_to(factory, "Factory", "Near story")
    result = run_command(factory, logins, "run")
    assert result.returncode == 0, result.stderr
    assert "A rule in the folder" in read_check(factory, "printed")[0]
