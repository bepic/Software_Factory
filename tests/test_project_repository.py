import psycopg
import pytest

from factory import ledger


def test_a_start_at_the_same_moment_cannot_remember_another_repo(runner):
    """The second of two first starts goes on, although its repo was not remembered."""
    ledger.remember_repository(runner, "Factory", "a" * 40)
    ledger.remember_repository(runner, "Factory", "a" * 40)

    with pytest.raises(psycopg.errors.RaiseException, match="Start again"):
        ledger.remember_repository(runner, "Factory", "b" * 40)

    assert ledger.list_first_commits(runner) == {"Factory": "a" * 40}
