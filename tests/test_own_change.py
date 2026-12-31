import pytest

from factory import ledger
from factory.own_change import record_own_change
from factory.workspace import run_git


@pytest.mark.parametrize(
    ("message", "name"), [("\n\nBe brief\n\nWhy", "Be brief"), ("", None)]
)
def test_an_unusual_commit_message_does_not_stop_the_factory(factory, message, name):
    """The ledger refuses an empty name, and the factory doesn't start."""
    folder = factory.repository
    (folder / "agents").mkdir(exist_ok=True)
    (folder / "agents/lead.md").write_text("Be brief.\n")
    run_git(folder, "add", "--all")
    exactly = ("--cleanup=verbatim", "--allow-empty-message", "--message", message)
    run_git(folder, "commit", "--quiet", *exactly)

    record_own_change(factory.runner, factory.config, folder)

    [change] = ledger.list_factory_changes(factory.runner)
    assert change["name"] == name
