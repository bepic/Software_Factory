"""Adds and removes projects with the owner's commands, as the owner would."""

import os
import subprocess
import sys

from project import write_settings
from test_project_settings import read_ledger

from factory import ledger

ADDRESS = "https://github.com/example/garden"
# In the owner's container there is neither a login of the runner nor a token.
NOT_THERE = (
    "FACTORY_PROJECT_REPOSITORY",
    "FACTORY_RUNNER_URL",
    "FACTORY_AGENT_URL",
    "GH_TOKEN",
)


def remember(factory, project="Factory", digit="a"):
    """Remember a repo for this project, as its first good start does."""
    ledger.remember_repository(factory.runner, project, digit * 40)


def run_as_owner(factory, logins, *arguments, address=None, typed=""):
    """Run a command with only the owner's login, and maybe an address."""
    settings = write_settings(factory.folder / "factory.toml", factory.config)
    environment = {
        name: value for name, value in os.environ.items() if name not in NOT_THERE
    }
    environment["FACTORY_OWNER_URL"] = logins.owner
    if address is not None:
        environment["FACTORY_PROJECT_REPOSITORY"] = address
    return subprocess.run(
        [sys.executable, "-m", "factory.command", "--config", settings, *arguments],
        env=environment,
        input=typed,
        capture_output=True,
        text=True,
        check=False,
    )


def add_project(factory, logins, name, address=ADDRESS, typed="yes\n"):
    return run_as_owner(
        factory, logins, "add-project", name, address=address, typed=typed
    )


def add_well(factory, logins, *names):
    """Add these projects in this order."""
    for name in names:
        result = add_project(factory, logins, name)
        assert result.returncode == 0, f"{name} was not added: {result.stderr}"


def read_sorted_ledger(admin_address):
    """Return all rows of all tables, in an order that a deletion doesn't change."""
    tables = read_ledger(admin_address)
    return {name: sorted(rows, key=repr) for name, rows in tables.items()}


def assert_refused(result, words):
    """Expect an error with exactly these words, and no question."""
    assert result.returncode != 0, f"It was not refused: {result.stdout}"
    assert (result.stdout + result.stderr).strip() == words
