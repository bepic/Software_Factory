"""A small real project for whole stories, with stand-in agents."""

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from psycopg.rows import dict_row

from factory import ledger
from factory.config import AGENT_NAMES, AgentSettings, CommandSettings, Config
from factory.runner import run_until_idle
from factory.workspace import run_git

NEW_TEST = """import calculator


def test_adds():
    add = getattr(calculator, "add", None)
    assert add is not None, "calculator can't add"
    assert add(1, 2) == 3
"""
ADD = "def add(first, second):\n    return first + second\n"
WRITE_TEST = {"write": {"tests/acceptance/test_add.py": NEW_TEST}}
WRITE_CODE = {"write": {"calculator.py": ADD}}
GOOD_SCRIPT = {"test_writing": [WRITE_TEST], "building": [WRITE_CODE]}
PYTHON = [sys.executable, "-B", "-m"]


def say(verdict, reason="Because", problems=()):
    answer = {"verdict": verdict, "reason": reason, "problems": list(problems)}
    return {"say": [{"answer": answer}]}


class Factory:
    """A small project, the runner's settings for it, and shortcuts for tests."""

    def __init__(self, folder: Path, runner, owner, person_id) -> None:
        self.folder = folder
        self.runner = runner
        self.owner = owner
        self.person_id = person_id
        self.repository = folder / "project"
        self._create_project()
        self.config = self._describe_config()

    def _create_project(self) -> None:
        files = {
            "calculator.py": "",
            "tests/test_existing.py": "def test_existing():\n    assert True\n",
            "pytest.ini": "[pytest]\npythonpath = .\naddopts = -p no:cacheprovider\n",
            "ruff.toml": "",
            ".gitignore": "__pycache__/\n.ruff_cache/\n",
        }
        for path, text in files.items():
            (self.repository / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repository / path).write_text(text)
        run_git(self.repository, "init", "--quiet", "--initial-branch=main")
        run_git(self.repository, "add", "--all")
        run_git(self.repository, "commit", "--quiet", "--message", "Start")

    def _describe_config(self) -> Config:
        nothing = [sys.executable, "-c", ""]
        merge = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
        merge += ["-C", "{repository}", "merge", "--no-ff", "--no-edit", "{branch}"]
        commands = CommandSettings(
            install=nothing,
            test=[*PYTHON, "pytest", "-c", "pytest.ini", "--junitxml={report}"],
            fetch=nothing,
            warn_about_sizes=nothing,
            lint=[*PYTHON, "ruff", "check", "--config", "ruff.toml"],
            check_format=[*PYTHON, "ruff", "format", "--check"],
            open_pull_request=nothing,
            check_pull_request=nothing,
            merge=merge,
            time_limit_seconds=30,
        )
        can_change = {
            "test_writer": ["tests/acceptance/*"],
            "lead": ["*"],
            "examiner": ["tests/examples/*"],
        }
        locked = ["tests/acceptance/*", "*conftest.py", "*pytest.ini", "*ruff.toml"]
        agents = {
            name: AgentSettings(
                tool="stand-in",
                model="none",
                billing="subscription",
                sign_in="CLAUDE_CODE_OAUTH_TOKEN",
                command=[
                    sys.executable,
                    str(Path(__file__).with_name("stand_in_agent.py")),
                    str(self.folder),
                ],
                time_limit_seconds=30,
                cost_cap_usd=Decimal(1),
                can_change=can_change.get(name, []),
                cannot_change=locked if name == "lead" else [],
            )
            for name in AGENT_NAMES
        }
        return Config(
            runner_name="test runner",
            repository=self.repository,
            worktrees=self.folder / "worktrees",
            base_ref="main",
            agent_user="",
            status_page=self.folder / "status.html",
            status_address="http://localhost",
            max_changed_lines=300,
            uncounted_files=[],
            commands=commands,
            agents=agents,
        )

    def run(self, **script) -> None:
        self.write_script(**script)
        run_until_idle(self.runner, self.config)

    def write_script(self, **script) -> None:
        (self.folder / "script.json").write_text(json.dumps(GOOD_SCRIPT | script))

    def change_command(self, name, command) -> None:
        # The settings are frozen so that the runner can't change them.
        object.__setattr__(self.config.commands, name, command)

    def change_agent(self, name, **settings) -> None:
        for setting, value in settings.items():
            object.__setattr__(self.config.agents[name], setting, value)

    def answer(self, approved, reason="My answer") -> None:
        job = self.list_jobs()[-1]
        ledger.answer_job(self.owner, job["id"], self.person_id, approved, reason)

    def list_jobs(self) -> list[dict]:
        return self.read("select * from factory.job order by id")

    def list_runs(self) -> list[dict]:
        return self.read("select * from factory.run order by id")

    def list_stages(self) -> list[tuple]:
        return [
            (job["stage"], job["fix_round"], job["state"]) for job in self.list_jobs()
        ]

    def last_verdict(self) -> dict:
        return self.read("select * from factory.verdict order by id")[-1]

    def list_tasks(self, stage) -> list[dict]:
        lines = (self.folder / "tasks.jsonl").read_text().splitlines()
        entries = [json.loads(line) for line in lines]
        return [entry for entry in entries if entry["stage"] == stage]

    def read(self, query) -> list[dict]:
        with self.runner.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(query).fetchall()


def write_settings(path: Path, config: Config) -> str:
    """Write settings as TOML, whose lists and strings match JSON's."""
    lines = []

    def add(settings) -> None:
        for name, value in vars(settings).items():
            if isinstance(value, Decimal):
                lines.append(f"{name} = {value}")
            elif isinstance(value, Path):
                lines.append(f"{name} = {json.dumps(str(value))}")
            elif name not in ("commands", "agents"):
                lines.append(f"{name} = {json.dumps(value)}")

    add(config)
    lines.append("[commands]")
    add(config.commands)
    for name, agent in config.agents.items():
        lines.append(f"[agents.{name}]")
        add(agent)
    path.write_text("\n".join(lines))
    return str(path)


def run_command(factory, logins, *arguments) -> subprocess.CompletedProcess:
    """Run the factory command as its owner would."""
    settings = write_settings(factory.folder / "factory.toml", factory.config)
    return subprocess.run(
        [sys.executable, "-m", "factory.command", "--config", settings, *arguments],
        env=os.environ
        | {
            "FACTORY_OWNER_URL": logins.owner,
            "FACTORY_RUNNER_URL": logins.runner,
            "BROWSER": "true",
        },
        capture_output=True,
        text=True,
        check=False,
    )
