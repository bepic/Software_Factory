import psycopg
import pytest

from factory import ledger
from factory.project_repository import RepositoryRefused, fetch_project_repository


def test_a_start_at_the_same_moment_cannot_remember_another_repo(runner):
    """The second of two first starts goes on, although its repo was not remembered."""
    ledger.remember_repository(runner, "Factory", "a" * 40)
    ledger.remember_repository(runner, "Factory", "a" * 40)

    with pytest.raises(psycopg.errors.RaiseException, match="Start again"):
        ledger.remember_repository(runner, "Factory", "b" * 40)

    assert ledger.list_first_commits(runner) == {"Factory": "a" * 40}


def test_factory_needs_an_address_once_its_repo_is_forgotten(factory, monkeypatch):
    """Without an address, Factory goes on building in the repo that was forgotten."""
    monkeypatch.delenv("FACTORY_PROJECT_REPOSITORY", raising=False)
    ledger.remember_repository(factory.runner, "Factory", "a" * 40)
    assert not fetch_project_repository(factory.runner, factory.config)

    ledger.forget_repository(factory.owner, "Factory")

    with pytest.raises(RepositoryRefused, match="address is not set"):
        fetch_project_repository(factory.runner, factory.config)
