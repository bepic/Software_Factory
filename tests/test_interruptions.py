import time

import pytest
from project import WRITE_CODE

from factory import ledger
from factory.checks import open_workspace
from factory.runner import run_until_idle
from factory.workspace import run_git


@pytest.fixture
def workspace(factory):
    (factory.repository / "data").mkdir()
    (factory.repository / "data/plan.txt").write_text("inside\n")
    run_git(factory.repository, "add", "--all")
    run_git(factory.repository, "commit", "--quiet", "--message", "Plan")
    workspace = open_workspace(factory.config, "story-1")
    workspace.reset("main")
    return workspace


def test_a_stop_before_the_next_agent_starts_loses_no_files(workspace):
    """A second stop, while the workspace is empty, replaces the stored files."""
    (workspace.path / "helper.py").write_text("half = 1\n")
    for _ in range(2):
        workspace.set_aside_unfinished("main", lambda _: True)
        workspace.reset("main")
        assert not (workspace.path / "helper.py").exists()

    assert workspace.bring_back_unfinished() == ["helper.py"]
    assert (workspace.path / "helper.py").read_text() == "half = 1\n"


def test_a_link_in_place_of_a_locked_folder_is_undone(workspace):
    """An allowed link hides that the files of a forbidden folder are gone."""
    (workspace.path / "data/plan.txt").unlink()
    (workspace.path / "data").rmdir()
    (workspace.path / "data").symlink_to("/tmp")

    workspace.set_aside_unfinished("main", lambda path: path == "data")
    workspace.reset("main")

    assert workspace.bring_back_unfinished() == []
    assert (workspace.path / "data/plan.txt").read_text() == "inside\n"


def stop_at_limit():
    limit = {"kind": "five_hour", "resets_at": time.time() + 3600}
    return {"say": [{"limit": limit}], "exit": 1}


def test_a_commit_before_a_limit_without_tokens_is_no_mismatch(story):
    """The step counts as never started, so the agent's own commit holds it back."""
    commit = "git add --all && git -c user.name=a -c user.email=a@b commit -qm mine"
    story.run(building=[WRITE_CODE | {"shell": commit} | stop_at_limit(), {}])
    run_until_idle(story.runner, story.config)

    assert story.read("select detail from factory.drift_flag") == []
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_the_wait_is_over_once_claude_works_again(story):
    """After a successful start by hand, new work still waits for the old reset."""
    story.run(architecture_check=[stop_at_limit()])
    assert ledger.find_wait(story.owner) is not None

    run_until_idle(story.runner, story.config)

    assert ledger.find_wait(story.owner) is None


def test_a_build_that_failed_its_checks_is_not_kept(story, monkeypatch):
    """A stop just before the result is recorded brings refused work back."""
    record_result = ledger.record_result

    def stop_at_refused_work(connection, job_id, result, run_id):
        if result.result == "failed":
            raise KeyboardInterrupt
        return record_result(connection, job_id, result, run_id)

    wrong = {"write": {"calculator.py": "def add(a, b):\n    return 7\n"}}
    with monkeypatch.context() as patched:
        patched.setattr(ledger, "record_result", stop_at_refused_work)
        with pytest.raises(KeyboardInterrupt):
            story.run(building=[wrong, WRITE_CODE])
    run_until_idle(story.runner, story.config)

    assert "unfinished_work" not in story.list_tasks("building")[1]["task"]
    assert story.list_stages()[2] == ("building", 0, "passed")


def test_a_refusal_that_was_not_recorded_changes_no_refused_file(story, monkeypatch):
    """A stop at the second refusal joins its files with the first one's problems."""
    record_result = ledger.record_result

    def stop_at_the_second_refusal(connection, job_id, result, run_id):
        if result.result == "waiting_on_owner":
            raise KeyboardInterrupt
        return record_result(connection, job_id, result, run_id)

    path = "tests/acceptance/test_add.py"
    first = "def test_first():\n    assert True\n"
    second = "def test_second():\n    assert True\n"
    turns = [{"write": {path: first}}, {"write": {path: second}}]
    turns.append({"shell": f"cp {path} ../../seen.py"})
    with monkeypatch.context() as patched:
        patched.setattr(ledger, "record_result", stop_at_the_second_refusal)
        with pytest.raises(KeyboardInterrupt):
            story.run(test_writing=turns)
    run_until_idle(story.runner, story.config)

    refused = story.list_tasks("test_writing")[2]["task"]["refused_tests"]
    assert "test_first is passed before the build" in refused["problems"][0]
    assert (story.folder / "seen.py").read_text() == first
