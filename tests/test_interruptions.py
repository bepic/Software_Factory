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
