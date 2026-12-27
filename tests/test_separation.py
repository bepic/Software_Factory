"""Checks what agents can reach when they run as a user of their own.

Only root can start a process as another user, so elsewhere these are skipped.
"""

import os
import pwd
import tempfile
from pathlib import Path

import pytest

from factory.processes import environment_for_agents, run_command
from factory.workspace import Workspace, find_commit, run_git

USER = "nobody"

pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="only root can do this")


@pytest.fixture
def folder():
    # pytest's own temporary folders are closed to other users.
    with tempfile.TemporaryDirectory() as path:
        Path(path).chmod(0o755)
        yield Path(path)


@pytest.fixture
def workspace(folder):
    repository = folder / "repository"
    run_git(folder, "init", "--quiet", "--initial-branch=main", str(repository))
    (repository / "code.py").write_text("old\n")
    run_git(repository, "add", "--all")
    run_git(repository, "commit", "--quiet", "--message", "Start")
    workspace = Workspace(repository, folder / "worktrees", "story-1", USER)
    workspace.reset("main")
    return workspace


def run_as_agent(folder, script):
    environment = environment_for_agents(USER)
    return run_command(["sh", "-c", script], folder, environment, 10, USER)


def test_an_agent_cannot_read_the_runners_passwords(folder):
    (folder / "secret").write_text("password")
    (folder / "secret").chmod(0o600)

    for path in (f"/proc/{os.getpid()}/environ", folder / "secret"):
        result = run_as_agent(folder, f"cat {path}")
        assert result.exit_code != 0
        assert "Permission denied" in result.output


def test_an_agent_only_gets_the_sign_in_it_needs(monkeypatch):
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "OPENCODE_AUTH_CONTENT", "GH_TOKEN"):
        monkeypatch.setenv(name, "x")

    environment = environment_for_agents(USER, "OPENCODE_AUTH_CONTENT")

    assert "OPENCODE_AUTH_CONTENT" in environment
    assert environment.keys().isdisjoint({"CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN"})
    assert environment["HOME"] == pwd.getpwnam(USER).pw_dir


def test_nothing_an_agent_started_outlives_it(folder):
    (folder / "open").mkdir(mode=0o777)
    (folder / "open").chmod(0o777)
    run_as_agent(folder, "setsid sh -c 'sleep 1; touch open/late' & sleep 0.2")

    run_as_agent(folder, "sleep 1.5")
    assert list((folder / "open").iterdir()) == []


def test_an_agent_can_change_the_workspace_but_not_the_repository(workspace):
    assert run_as_agent(workspace.path, "echo new > code.py").exit_code == 0
    assert workspace.list_changes("main") == ["code.py"]
    workspace.commit("Build")

    workspace.reset("story-1")
    assert run_as_agent(workspace.path, "echo newer > code.py").exit_code == 0

    for path in ("code.py", ".git/config"):
        script = f"echo x >> {workspace.repository / path}"
        assert run_as_agent(workspace.path, script).exit_code != 0


def test_git_ignores_settings_that_an_agent_planted(workspace, folder):
    planted = run_as_agent(
        workspace.path,
        "rm .git && git init --quiet . && "
        f"git config core.fsmonitor 'touch {folder}/tricked; false' && "
        "echo new > code.py",
    )
    assert planted.exit_code == 0, planted.output

    assert workspace.list_changes("main") == ["code.py"]
    workspace.reset(find_commit(workspace.repository, "main"))
    assert not (folder / "tricked").exists()
    assert (workspace.path / "code.py").read_text() == "old\n"

    workspace.remove()
    assert not workspace.path.exists()


def test_a_file_with_a_second_name_is_not_handed_over(workspace, folder):
    outside = folder / "outside"
    outside.write_text("mine")
    os.link(outside, workspace.path / "ignored")
    (workspace.path / ".gitignore").write_text("ignored\n")

    workspace.reset("main")

    assert outside.stat().st_uid == 0
