"""Runs factory-github with real git and a stand-in for gh."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from factory.workspace import run_git

GH = """#!{python}
import json, pathlib, subprocess, sys
here = pathlib.Path({folder!r})
arguments = sys.argv[1:]
with (here / "calls").open("a") as file:
    file.write(json.dumps(arguments) + "\\n")
answers = json.loads((here / "answers").read_text())
if arguments[:2] == ["pr", "merge"]:
    remote = here / "remote.git"
    head = arguments[arguments.index("--match-head-commit") + 1]
    subprocess.run(["git", "-C", remote, "update-ref", "refs/heads/main", head],
                   check=True)
if arguments[:2] == ["pr", "checks"] and not answers["checks"]:
    sys.exit("no checks reported on the 'story-1' branch")
if arguments[:2] == ["pr", "checks"]:
    print(json.dumps(answers["checks"]))
if arguments[:2] == ["pr", "list"]:
    print(json.dumps(answers["open"]))
if arguments[:2] == ["pr", "create"]:
    print("https://github.com/a/b/pull/7")
if arguments[:2] == ["pr", "view"]:
    print(json.dumps({{"headRefOid": answers["head"]}}))
if arguments[:2] == ["run", "list"]:
    print('[{{"databaseId": 5}}]')
if arguments[:2] == ["run", "view"]:
    print("test_adds failed")
"""


@pytest.fixture
def github(tmp_path):
    folder = tmp_path / "work"
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(remote))
    run_git(tmp_path, "clone", "--quiet", str(remote), str(folder))
    for branch in ("main", "story-1"):
        run_git(folder, "checkout", "--quiet", "-B", branch)
        (folder / branch).write_text("")
        run_git(folder, "add", "--all")
        run_git(folder, "commit", "--quiet", "--message", branch)
        if branch == "main":
            run_git(folder, "push", "--quiet", "origin", "main")
    program = tmp_path / "gh"
    program.write_text(GH.format(python=sys.executable, folder=str(tmp_path)))
    program.chmod(0o755)
    head = run_git(folder, "rev-parse", "HEAD").strip()

    def run(*arguments, checks=(), already_open=()):
        answers = {"checks": list(checks), "open": list(already_open), "head": head}
        (tmp_path / "answers").write_text(json.dumps(answers))
        return subprocess.run(
            [Path(sys.executable).with_name("factory-github"), *arguments],
            cwd=folder,
            env=os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )

    run.folder, run.remote, run.head = folder, remote, head
    run.read_calls = lambda: (tmp_path / "calls").read_text()
    return run


def test_opening_pushes_the_branch_and_prints_the_address(github):
    result = github("open", "story-1", "--title", "Add numbers")

    assert result.stdout == "https://github.com/a/b/pull/7\n"
    assert run_git(github.remote, "rev-parse", "story-1").strip() == github.head
    assert "Add numbers" in github.read_calls()


def test_opening_again_reuses_the_open_pull_request(github):
    result = github(
        *("open", "story-1", "--title", "Add numbers"),
        already_open=[{"url": "https://github.com/a/b/pull/3"}],
    )

    assert result.stdout == "https://github.com/a/b/pull/3\n"
    assert "create" not in github.read_calls()


def test_passing_checks_pass(github):
    checks = [{"name": "tests", "bucket": "pass"}, {"name": "x", "bucket": "skipping"}]

    assert github("check", "story-1", checks=checks).returncode == 0


def test_failing_checks_show_their_output(github):
    result = github("check", "story-1", checks=[{"name": "tests", "bucket": "fail"}])

    assert result.returncode == 1
    assert "Failed: tests" in result.stdout
    assert "test_adds failed" in result.stdout


def test_unfinished_checks_are_not_the_leads_fault(github):
    result = github("check", "story-1", checks=[{"name": "tests", "bucket": "pending"}])

    assert result.returncode == 2


def test_merging_updates_the_local_copy_of_main(github):
    github("open", "story-1", "--title", "Add numbers")
    result = github("merge", "story-1")

    assert result.returncode == 0, result.stderr
    assert run_git(github.folder, "rev-parse", "origin/main").strip() == github.head
    assert run_git(github.remote, "branch", "--list", "story-1") == ""
