"""All tests run before "Write tests", unless GitHub passed exactly the same content.

Whole stories run here one after the other, with stand-in agents and real git. The
project's test command and its commands for GitHub note each time they are used, and
which agent had started last. So a run of all tests before the new tests are written
can be told from the one after the build.
"""

import json
import os
import sys
from pathlib import Path

import pytest
from interruptions import run_to_the_end, start, stop_when

from factory import ledger
from factory.runner import run_until_idle
from factory.workspace import run_git

OLD = "tests/acceptance/test_old.py"
SHARED = "tests/acceptance/shared.py"
OLD_SHARED = "def find_one():\n    return 1\n"
OLD_TEST = """from shared import find_one


def test_old():
    assert find_one() == 1
"""
# The old test file can't run with this helper, and the new one only runs with it.
NEW_SHARED = "def find_number():\n    return 1\n"
NEW_TEST = """import importlib.util

from shared import find_number


def test_old():
    assert find_number() == 1


def test_two():
    assert importlib.util.find_spec("two") is not None
"""
PASSES_ALREADY = "\n\ndef test_loose():\n    assert True\n"
BLOCKED_BY_TESTS = "Existing tests fail before work starts"
RECORDER = """import json, pathlib, subprocess, sys, time

here = pathlib.Path("FOLDER")
kind, *arguments = sys.argv[1:]
tasks = here / "tasks.jsonl"
agents = tasks.read_text().splitlines() if tasks.exists() else []
entry = {"kind": kind, "last_agent": json.loads(agents[-1])["stage"] if agents else ""}
if kind == "test":
    report, *paths = arguments
    entry["paths"] = paths
    entry["files"] = {
        str(path): path.read_text() for path in pathlib.Path("tests").rglob("*.py")
    }
    is_old = paths and not any("test_two" in text for text in entry["files"].values())
    if is_old and (here / "hold").exists():
        (here / "hold").rename(here / "reached")
        deadline = time.monotonic() + 60
        while not (here / "released").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        sys.exit("The factory was stopped during this run")
    arguments = [sys.executable, "-B", "-m", "pytest", "-c", "pytest.ini"]
    arguments += [f"--junitxml={report}", *paths]
with (here / "used.jsonl").open("a") as file:
    file.write(json.dumps(entry) + "\\n")
if arguments:
    sys.exit(subprocess.run(arguments).returncode)
"""


@pytest.fixture
def project(factory, monkeypatch):
    """A project whose commands note their use, as does anything that calls gh."""
    recorder = factory.folder / "recorder.py"
    recorder.write_text(RECORDER.replace("FOLDER", str(factory.folder)))
    record = [sys.executable, str(recorder)]
    factory.change_command("test", [*record, "test", "{report}"])
    factory.change_command("merge", [*record, "merge", *factory.config.commands.merge])
    for name in ("fetch", "open_pull_request", "check_pull_request"):
        factory.change_command(name, [*record, name])
    programs = factory.folder / "programs"
    programs.mkdir()
    (programs / "gh").write_text(f"#!/bin/sh\nexec {' '.join(record)} gh\n")
    (programs / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    return factory


def write_new_test(name):
    text = (
        "import importlib.util\n\n\n"
        f"def test_{name}():\n"
        f'    assert importlib.util.find_spec("{name}") is not None\n'
    )
    return {"write": {f"tests/acceptance/test_{name}.py": text}}


def approve_story(project, name, demoable=False):
    body = {"criteria": [name], "demoable": demoable, "before": "No", "after": "Yes"}
    draft = ledger.Draft("story", name, body, "Needed")
    proposal_id = ledger.propose_as_person(project.owner, project.person_id, draft)
    ledger.approve_proposal(project.owner, proposal_id, project.person_id)


def write_script(project, name, test_writing=None, building=None):
    """Write what the agents do next. Turns count on from the stories before."""
    turns = {
        "test_writing": test_writing or [write_new_test(name)],
        "building": building or [{"write": {f"{name}.py": "DONE = True\n"}}],
    }
    has_run = (project.folder / "tasks.jsonl").exists()
    for stage in turns:
        done = len(project.list_tasks(stage)) if has_run else 0
        turns[stage] = [{}] * done + turns[stage]
    project.write_script(**turns)


def list_used(project):
    path = project.folder / "used.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    return [json.loads(line) for line in lines]


def go_on(project):
    run_until_idle(project.runner, project.config)


def run_story(project, name, demoable=False, **turns):
    """Run a new story as far as it goes, and return each use of a command."""
    known = len(list_used(project))
    approve_story(project, name, demoable)
    write_script(project, name, **turns)
    go_on(project)
    if demoable:
        assert project.list_stages()[-1] == ("demo", 0, "waiting_on_owner")
        project.answer(approved=True)
        go_on(project)
    return list_used(project)[known:]


def list_test_runs(used, is_built=False):
    """List what each test run was given, before or after the build."""
    return [
        entry["paths"]
        for entry in used
        if entry["kind"] == "test" and (entry["last_agent"] == "building") == is_built
    ]


def count_full_runs(used):
    """Count how often all tests ran before the story's new tests were accepted."""
    return list_test_runs(used).count([])


def list_github_uses(used):
    return [
        (entry["kind"], entry["last_agent"])
        for entry in used
        if entry["kind"] not in ("test", "fetch")
    ]


def assert_merged(project):
    assert project.list_stages()[-1] == ("architecture_record", 0, "passed")


def read_main(project, path):
    return run_git(project.repository, "show", f"main:{path}")


def commit_by_hand(project, files):
    for path, text in files.items():
        (project.repository / path).parent.mkdir(parents=True, exist_ok=True)
        (project.repository / path).write_text(text)
    run_git(project.repository, "add", "--all")
    run_git(project.repository, "commit", "--quiet", "--message", "By hand")


def merge_by_hand(project, branch):
    run_git(project.repository, "merge", "--quiet", "--no-ff", "--no-edit", branch)


def change_and_undo(project):
    commit_by_hand(project, {"factory.toml": "limit = 1\n"})
    run_git(project.repository, "revert", "--no-edit", "HEAD")


@pytest.mark.parametrize("demoable", [False, True], ids=["no demo", "demo"])
def test_a_story_after_a_merged_story_starts_without_the_run(project, demoable):
    """The same tests run twice, GitHub is asked, or the run after the build is gone."""
    first = run_story(project, "one", demoable)
    second = run_story(project, "two")

    assert list_test_runs(first) == [[], ["tests/acceptance/test_one.py"]]
    assert list_test_runs(second) == [["tests/acceptance/test_two.py"]]
    assert list_test_runs(second, is_built=True) == [[]]
    assert list_github_uses(second) == list_github_uses(first)
    assert_merged(project)


def merge_story(project, name):
    run_story(project, name)
    assert_merged(project)


def change_after_a_story(project):
    merge_story(project, "one")
    commit_by_hand(project, {"factory.toml": "limit = 1\n"})


def change_and_undo_after_a_story(project):
    merge_story(project, "one")
    change_and_undo(project)


def merge_own_pull_request(project):
    merge_story(project, "one")
    run_git(project.repository, "checkout", "--quiet", "-b", "by-hand")
    commit_by_hand(project, {"factory.toml": "limit = 1\n"})
    run_git(project.repository, "checkout", "--quiet", "main")
    merge_by_hand(project, "by-hand")


def change_and_undo_during_the_demo(project):
    approve_story(project, "one", demoable=True)
    write_script(project, "one")
    go_on(project)
    change_and_undo(project)
    project.answer(approved=True)
    go_on(project)
    assert_merged(project)


def merge_with_something_else(project):
    merge = project.config.commands.merge
    add_file = (
        '"$@" && cd "$0" && echo "limit = 1" > factory.toml && git add --all && '
        "git -c user.name=Test -c user.email=test@localhost commit -q --amend --no-edit"
    )
    project.change_command("merge", ["sh", "-c", add_file, "{repository}", *merge])
    merge_story(project, "one")
    assert read_main(project, "factory.toml") == "limit = 1\n"
    project.change_command("merge", merge)


def merge_after_a_yes_to_a_blocked_step(project):
    check = project.config.commands.check_pull_request
    project.change_command("check_pull_request", ["sh", "-c", "exit 2"])
    run_story(project, "one")
    assert project.list_stages()[-1] == ("demo", 0, "blocked")
    project.answer(approved=True)
    merge_by_hand(project, f"story-{project.list_jobs()[-1]['story_id']}")
    project.change_command("check_pull_request", check)


def merge_although_github_failed(project):
    check = project.config.commands.check_pull_request
    project.change_command("check_pull_request", ["sh", "-c", "exit 1"])
    builds = [{"write": {"one.py": f"DONE = {number}\n"}} for number in (1, 2, 3)]
    run_story(project, "one", building=builds)
    assert project.list_stages()[-1] == ("demo", 2, "waiting_on_owner")
    merge_by_hand(project, f"story-{project.list_jobs()[-1]['story_id']}")
    project.change_command("check_pull_request", check)


@pytest.mark.parametrize(
    "prepare",
    [
        change_after_a_story,
        change_and_undo_after_a_story,
        merge_own_pull_request,
        change_and_undo_during_the_demo,
        merge_with_something_else,
        merge_after_a_yes_to_a_blocked_step,
        merge_although_github_failed,
    ],
)
def test_all_tests_run_unless_github_passed_exactly_this_merge(project, prepare):
    """The run is skipped for content that GitHub never passed as part of a story."""
    prepare(project)
    # The first attempt writes nothing, so there is a second one.
    after_it = run_story(project, "two", test_writing=[{}, write_new_test("two")])
    assert count_full_runs(after_it) == 2
    assert_merged(project)

    assert count_full_runs(run_story(project, "three")) == 0


def test_only_older_tests_in_a_changed_file_may_pass_already(project):
    """An older test is refused, a new passing one isn't, or old and new files mix."""
    commit_by_hand(project, {OLD: OLD_TEST, SHARED: OLD_SHARED})
    merge_story(project, "one")
    before = {
        path: read_main(project, path)
        for path in run_git(project.repository, "ls-files", "tests").splitlines()
    }
    known = len(project.list_jobs())
    first = {OLD: NEW_TEST + PASSES_ALREADY, SHARED: NEW_SHARED}
    turns = [{"write": first}, {"write": {OLD: NEW_TEST}}]
    used = run_story(project, "two", test_writing=turns)

    assert count_full_runs(used) == 0
    assert project.list_stages()[known + 1 : known + 3] == [
        ("test_writing", 0, "failed"),
        ("test_writing", 1, "passed"),
    ]
    refusal = project.list_tasks("test_writing")[-1]["task"]["verdicts"][-1]
    [problem] = refusal["evidence"]["problems"]
    assert "test_loose is passed before the build" in problem
    runs = [entry for entry in used if entry["kind"] == "test" and entry["paths"]]
    old_runs = [set(run["paths"]) for run in runs if run["files"] == before]
    assert old_runs, "The older file never ran with all files as they were"
    # The helper has no tests, so naming it too makes no difference.
    assert all(paths - {SHARED} == {OLD} for paths in old_runs)
    assert_merged(project)
    assert read_main(project, OLD) == NEW_TEST


def test_an_older_file_that_fails_blocks_the_story(project):
    """Tests are built on although the older file already failed without them."""
    broken = project.folder / "broken"
    old_test = (
        f'import pathlib\n\nBROKEN = pathlib.Path("{broken}")  # fmt: skip\n\n\n'
        "def test_old():\n    assert not BROKEN.exists()\n"
    )
    commit_by_hand(project, {OLD: old_test})
    merge_story(project, "one")
    broken.touch()
    new_test = (
        old_test + '\n\ndef test_two():\n    assert pathlib.Path("two.py").exists()\n'
    )
    write = {"write": {OLD: new_test}}
    copy_first = {"shell": f"cp {OLD} ../../seen.py"}
    write_again = {"shell": f"{copy_first['shell']} && cp ../../new.py {OLD}"}
    (project.folder / "new.py").write_text(new_test)
    used = run_story(project, "two", test_writing=[write, write_again])

    assert count_full_runs(used) == 0
    assert project.list_stages()[-1] == ("test_writing", 0, "blocked")
    assert project.last_verdict()["reason"].startswith(BLOCKED_BY_TESTS)

    broken.unlink()
    project.answer(approved=True)
    go_on(project)

    assert (project.folder / "seen.py").read_text() == old_test
    assert_merged(project)
    assert read_main(project, OLD) == new_test


def test_a_stop_while_the_older_file_runs_keeps_the_new_tests(project, logins):
    """The older version of the files replaces the new tests after a stop."""
    commit_by_hand(project, {OLD: OLD_TEST, SHARED: OLD_SHARED})
    # Not run in this process, which would keep the runner's name.
    approve_story(project, "one")
    write_script(project, "one")
    run_to_the_end(project, logins)
    new_file = write_new_test("two")["write"]
    written = {OLD: NEW_TEST, SHARED: NEW_SHARED} | new_file
    approve_story(project, "two")
    # The second test writer adds nothing, so it needs the files of the first.
    write_script(project, "two", test_writing=[{"write": written}, {}])
    (project.folder / "hold").touch()
    process = start(project, logins)

    def is_reached():
        is_there = (project.folder / "reached").exists()
        assert is_there or process.poll() is None, "The older file never ran by itself"
        return is_there

    stop_when(process, is_reached)
    (project.folder / "released").touch()
    run_to_the_end(project, logins)

    assert_merged(project)
    assert {path: read_main(project, path) for path in written} == written


def test_broken_test_tools_use_the_correction_after_a_skipped_run(project):
    """The story blocks, or the new tests are lost, when the tools break unnoticed."""
    broken = project.folder / "broken"
    tools = (
        "import pathlib\n\nimport pytest\n\n"
        f'BROKEN = pathlib.Path("{broken}")  # fmt: skip\n\n\n'
        "@pytest.fixture(autouse=True)\ndef database():\n"
        '    if BROKEN.exists():\n        raise OSError("The database is gone")\n'
    )
    commit_by_hand(project, {"tests/conftest.py": tools})
    merge_story(project, "one")
    known = len(project.list_jobs())
    broken.touch()
    repair = {"shell": f"rm {broken}"}
    run_story(project, "two", test_writing=[write_new_test("two"), repair])

    assert project.list_stages()[known + 1 : known + 3] == [
        ("test_writing", 0, "failed"),
        ("test_writing", 1, "passed"),
    ]
    refused = project.list_tasks("test_writing")[-1]["task"]["refused_tests"]
    assert "The database is gone" in " ".join(refused["problems"])
    assert_merged(project)


def test_the_design_says_when_the_run_is_skipped():
    """The design still promises a run of all tests before every story."""
    design = Path(__file__).parents[2] / "docs" / "v1.md"
    assert (
        "confirms existing tests pass. It skips that test run if the ledger shows that "
        "GitHub passed exactly the same content. 4. **Test writer**"
    ) in " ".join(design.read_text().split())
