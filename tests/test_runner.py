"""Runs whole stories with stand-in agents, real git and real test runs."""

import json
import os
import signal
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest
from psycopg.rows import dict_row

from factory import ledger
from factory.config import AGENT_NAMES, AgentSettings, CommandSettings, Config
from factory.runner import RunnerNameTaken, run_until_idle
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
            lint=[*PYTHON, "ruff", "check", "--config", "ruff.toml"],
            open_pull_request=nothing,
            check_pull_request=nothing,
            merge=merge,
            time_limit_seconds=30,
        )
        can_change = {"test_writer": ["tests/acceptance/*"], "lead": ["*"]}
        locked = ["tests/acceptance/*", "*conftest.py", "*pytest.ini", "*ruff.toml"]
        agents = {
            name: AgentSettings(
                tool="stand-in",
                model="none",
                billing="subscription",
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


@pytest.fixture
def factory(tmp_path, runner, owner, person_id):
    return Factory(tmp_path, runner, owner, person_id)


@pytest.fixture
def story(owner, person_id, factory):
    """A story that needs no demo, so it can run from start to merge."""
    body = {"criteria": ["Adds"], "demoable": False, "before": "No", "after": "Yes"}
    draft = ledger.Draft("story", "Add numbers", body, "Needed")
    proposal_id = ledger.propose_as_person(owner, person_id, draft)
    ledger.approve_proposal(owner, proposal_id, person_id)
    return factory


def test_a_story_goes_from_approval_to_merge(story):
    story.run()

    assert story.list_stages() == [
        ("architecture_check", 0, "passed"),
        ("test_writing", 0, "passed"),
        ("building", 0, "passed"),
        ("reviewing", 0, "passed"),
        ("demo", 0, "passed"),
        ("merging", 0, "passed"),
        ("architecture_record", 0, "passed"),
    ]
    assert run_git(story.repository, "show", "main:calculator.py") == ADD
    assert run_git(story.repository, "branch", "--list", "story-*") == ""
    assert list(story.config.worktrees.iterdir()) == []
    assert "+def add" in story.list_tasks("reviewing")[0]["task"]["diff"]


@pytest.mark.usefixtures("story_id")
def test_a_demoable_story_waits_until_the_owner_approves(factory):
    factory.run()
    assert factory.list_stages()[-1] == ("demo", 0, "waiting_on_owner")
    assert run_git(factory.repository, "show", "main:calculator.py") == ""

    factory.answer(approved=True)
    factory.run()

    assert run_git(factory.repository, "show", "main:calculator.py") == ADD


@pytest.mark.usefixtures("story_id")
def test_a_declined_demo_goes_back_with_the_owners_reason(factory):
    factory.run(building=[WRITE_CODE, {"write": {"calculator.py": ADD + "\n"}}])
    factory.answer(approved=False, reason="Wrong place")
    run_until_idle(factory.runner, factory.config)

    task = factory.list_tasks("building")[1]["task"]
    assert task["verdicts"][-1]["reason"] == "Wrong place"


@pytest.mark.parametrize(
    ("test", "problem"),
    [
        ("def test_new():\n    assert True\n", "passed before the build"),
        ("import missing\n\n\nmissing.go()\n", "wrong reason"),
        ("def test_new():\n    import missing  # noqa: F401\n", "wrong reason"),
        (
            "import pytest\n\n\n@pytest.fixture\ndef broken():\n    assert False\n\n\n"
            "def test_new(broken):\n    assert not broken\n",
            "wrong reason",
        ),
        (
            "import pytest\n\n\n@pytest.mark.skip\ndef test_new():\n    assert False\n",
            "skipped before the build",
        ),
        ("import os\n" + NEW_TEST, "linter failed"),
        ("", "No test fails"),
    ],
)
def test_bad_new_tests_go_back_once_then_to_the_owner(story, test, problem):
    write = {"write": {"tests/acceptance/test_new.py": test}}
    story.run(test_writing=[write, write])

    assert story.list_stages()[1:] == [
        ("test_writing", 0, "failed"),
        ("test_writing", 1, "waiting_on_owner"),
    ]
    assert problem in " ".join(story.last_verdict()["evidence"]["problems"])


def test_a_failing_build_gets_two_fix_rounds_then_the_owner(story):
    wrong = [
        {"write": {"calculator.py": f"def add(a, b):\n    return {number}\n"}}
        for number in (7, 8, 9)
    ]
    story.run(building=[*wrong, WRITE_CODE])

    assert story.list_stages()[2:] == [
        ("building", 0, "failed"),
        ("building", 1, "failed"),
        ("building", 2, "waiting_on_owner"),
    ]
    second_task = story.list_tasks("building")[1]["task"]
    assert "test_adds" in second_task["verdicts"][-1]["evidence"]["problems"][0]

    story.answer(approved=True)
    run_until_idle(story.runner, story.config)
    assert run_git(story.repository, "show", "main:calculator.py") == ADD


def test_breaking_an_existing_test_fails_the_build(story):
    broken = "def test_existing():\n    assert False\n"
    both = {"write": {"calculator.py": ADD, "tests/test_existing.py": broken}}
    fix = {"write": {"tests/test_existing.py": broken.replace("False", "True")}}
    story.run(building=[both, fix])

    assert ("building", 0, "failed") in story.list_stages()
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


@pytest.mark.parametrize(
    "path", ["tests/acceptance/test_add.py", "tests/conftest.py", "pytest.ini"]
)
def test_the_lead_cannot_change_locked_files(story, path):
    cheat = {"write": {"calculator.py": ADD, path: ""}}
    story.run(building=[cheat, WRITE_CODE])

    assert story.list_stages()[2:4] == [
        ("building", 0, "failed"),
        ("building", 1, "passed"),
    ]
    assert path in story.list_runs()[2]["failure_reason"]
    assert run_git(story.repository, "show", "main:pytest.ini") != ""


def test_locked_tests_stay_locked_even_if_the_settings_forget_them(story):
    story.change_agent("lead", cannot_change=[])
    easier = "def test_adds():\n    assert True\n"
    cheat = {"write": {"tests/acceptance/test_add.py": easier}}
    story.run(building=[cheat])

    assert story.list_stages()[2] == ("building", 0, "failed")
    verdicts = story.list_tasks("building")[1]["task"]["verdicts"]
    assert verdicts[-1]["evidence"]["problems"] == ["A locked test was changed"]


def test_committing_a_forbidden_change_does_not_hide_it(story):
    hide = {
        "write": {"tests/acceptance/test_add.py": ""},
        "shell": "git -c user.name=a -c user.email=a@b commit -qam hidden",
    }
    story.run(building=[hide, WRITE_CODE])

    assert ("building", 0, "failed") in story.list_stages()


def test_a_lead_that_commits_its_own_work_is_accepted(story):
    commit = {"shell": "git -c user.name=a -c user.email=a@b commit -qam mine"}
    story.run(building=[WRITE_CODE | commit])

    assert story.list_stages()[2] == ("building", 0, "passed")


def test_leaving_the_storys_branch_rejects_the_run(story):
    leave = WRITE_CODE | {"shell": "git checkout -q -b elsewhere"}
    story.run(building=[leave, WRITE_CODE])

    assert ("building", 0, "failed") in story.list_stages()
    assert run_git(story.repository, "show", "main:calculator.py") == ADD


def test_a_reviewer_that_edits_code_is_blocked(story):
    story.run(reviewing=[WRITE_TEST | {"write": {"calculator.py": "sneaky = 1\n"}}])

    assert story.list_stages()[-1] == ("reviewing", 0, "blocked")


def test_a_rejected_review_goes_back_to_the_lead(story):
    better = {"write": {"calculator.py": "# Adds\n" + ADD}}
    story.run(
        building=[WRITE_CODE, better],
        reviewing=[say("failed", "Unclear", ["Say what it does"])],
    )

    assert ("reviewing", 0, "failed") in story.list_stages()
    assert ("building", 1, "passed") in story.list_stages()
    evidence = story.list_tasks("building")[1]["task"]["verdicts"][-1]["evidence"]
    assert evidence == {"problems": ["Say what it does"]}


def test_an_architecture_conflict_stops_for_the_owner(story):
    story.run(architecture_check=[say("ask_owner", "Conflicts with a decision")])

    assert story.list_stages() == [("architecture_check", 0, "waiting_on_owner")]


def test_a_large_change_asks_the_owner_only_once(story):
    object.__setattr__(story.config, "max_changed_lines", 5)
    better = {"write": {"calculator.py": "# Adds\n" + ADD}}
    story.run(building=[WRITE_CODE, better], reviewing=[say("failed")])
    assert story.list_stages()[-1] == ("building", 0, "waiting_on_owner")

    story.answer(approved=True)
    run_until_idle(story.runner, story.config)

    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_declining_a_large_change_ends_the_story(story):
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run()
    story.answer(approved=False)

    assert run_until_idle(story.runner, story.config) == 0


def test_a_run_over_its_time_limit_is_killed(story):
    story.change_agent("lead", time_limit_seconds=1)
    slow = {"shell": "sleep 40 & echo $! > ../child", "say": [], "sleep": 40}
    started = time.monotonic()
    story.run(building=[slow, WRITE_CODE])

    # A surviving child would keep the runner waiting until it finished.
    assert time.monotonic() - started < 30
    assert story.list_stages()[2:4] == [
        ("building", 0, "failed"),
        ("building", 1, "passed"),
    ]
    assert story.list_runs()[2]["outcome"] == "killed"
    assert_stopped(int((story.config.worktrees / "child").read_text()))


def test_a_run_over_its_cost_cap_is_killed_and_its_cost_kept(story):
    spend = [{"usage": {"input_tokens": 9, "estimated_cost_usd": 1.5}}]
    story.run(building=[{"say": spend, "sleep": 60}, WRITE_CODE])

    run = story.list_runs()[2]
    assert (run["outcome"], run["estimated_cost_usd"]) == ("killed", Decimal("1.5"))
    assert ("building", 0, "failed") in story.list_stages()


def test_tool_calls_are_stored_with_their_run(story):
    call = {"tool": "Read", "target": "a.py", "result_characters": 9, "failed": False}
    passed = {"verdict": "passed", "reason": "Fine", "problems": []}
    story.run(architecture_check=[{"say": [{"tool_call": call}, {"answer": passed}]}])

    [stored] = story.read("select * from factory.tool_call")
    assert stored["run_id"] == story.list_runs()[0]["id"]
    assert call.items() <= stored.items()


@pytest.mark.parametrize(
    "bad",
    [
        {"say": [{"tool_call": {"tool": "Read"}}]},
        {"say": ["not json"]},
        {"say": [{"thought": "hm"}]},
        {"say": [{"answer": {"verdict": "maybe", "reason": "x", "problems": []}}]},
        {"say": [{"usage": {"input_tokens": -1}}]},
        {"say": []},
        {"exit": 3},
    ],
)
def test_an_unusable_answer_gets_one_retry_then_blocks(story, bad):
    story.run(architecture_check=[bad, bad])

    assert story.list_stages() == [("architecture_check", 0, "blocked")]
    assert [run["outcome"] for run in story.list_runs()] == ["failed", "failed"]

    story.answer(approved=True)
    run_until_idle(story.runner, story.config)
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_nothing_is_built_on_failing_tests(story):
    test = story.repository / "tests/test_existing.py"
    test.write_text("def test_existing():\n    assert False\n")
    run_git(story.repository, "commit", "--quiet", "--all", "--message", "Break")
    story.run()

    assert story.list_stages()[-1] == ("test_writing", 0, "blocked")


@pytest.mark.parametrize(
    ("command", "last_stage"),
    [
        ("install", ("architecture_check", 0, "blocked")),
        ("open_pull_request", ("demo", 0, "blocked")),
        ("merge", ("merging", 0, "blocked")),
    ],
)
def test_a_broken_project_command_blocks_the_story(story, command, last_stage):
    story.change_command(command, ["no-such-command"])
    story.run()

    assert story.list_stages()[-1] == last_stage


def test_a_merge_that_did_nothing_is_not_believed(story):
    story.change_command("merge", [sys.executable, "-c", ""])
    story.run()

    assert story.list_stages()[-1] == ("merging", 0, "blocked")


def test_failing_pull_request_checks_go_back_to_the_lead(story):
    story.change_command("check_pull_request", ["no-such-command"])
    story.run(building=[WRITE_CODE, {"write": {"calculator.py": ADD + "\n"}}])

    assert ("demo", 0, "failed") in story.list_stages()
    assert ("building", 1, "passed") in story.list_stages()


def test_agents_never_see_the_owners_login(story, monkeypatch):
    for name in ("FACTORY_OWNER_URL", "FACTORY_RUNNER_URL", "GH_TOKEN"):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("FACTORY_AGENT_URL", "allowed")
    story.run()

    environment = set(story.list_tasks("building")[0]["environment"])
    assert {"FACTORY_AGENT_URL", "FACTORY_RUN_ID"} <= environment
    assert environment.isdisjoint({"FACTORY_OWNER_URL", "FACTORY_RUNNER_URL"})
    assert "GH_TOKEN" not in environment


def test_two_runners_cannot_share_a_name(story, logins):
    with ledger.connect(logins.runner) as other:
        ledger.hold_runner_name(other, story.config.runner_name)
        with pytest.raises(RunnerNameTaken):
            story.run()


def test_a_killed_runner_resumes_where_it_left_off(story, logins):
    half_done = {"write": {"calculator.py": "half = 1\n", "junk.py": ""}}
    spend = [{"usage": {"input_tokens": 42}}]
    story.write_script(building=[half_done | {"say": spend, "sleep": 60}, WRITE_CODE])
    settings = write_settings(story.folder / "factory.toml", story.config)
    command = [sys.executable, "-m", "factory.command", "run", "--config", settings]
    environment = os.environ | {"FACTORY_RUNNER_URL": logins.runner}

    first = subprocess.Popen(command, env=environment)
    wait_until(lambda: any(run["input_tokens"] for run in story.list_runs()))
    first.send_signal(signal.SIGKILL)
    first.wait()
    agent_id = story.list_tasks("building")[0]["id"]
    os.kill(agent_id, 0)
    subprocess.run(command, env=environment, check=True)

    assert_stopped(agent_id)
    assert story.list_stages()[2] == ("building", 0, "passed")
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")
    interrupted = story.list_runs()[2]
    assert (interrupted["outcome"], interrupted["input_tokens"]) == ("killed", 42)
    assert "junk.py" not in run_git(story.repository, "ls-tree", "-r", "main")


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


def wait_until(is_true, seconds=30) -> None:
    deadline = time.monotonic() + seconds
    while not is_true():
        assert time.monotonic() < deadline, "It never happened"
        time.sleep(0.05)


def assert_stopped(process_id: int) -> None:
    def is_stopped() -> bool:
        state = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(process_id)],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        # A finished process stays listed as Z until its parent notices.
        return state == "" or state.startswith("Z")

    wait_until(is_stopped, seconds=5)
