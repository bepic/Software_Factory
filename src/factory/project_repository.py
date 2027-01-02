"""Fetches the repo of a project, but only once it is known to be the right one."""

import os
import re
import tempfile
import time
from contextlib import suppress
from pathlib import Path

import psycopg

from factory import ledger
from factory.config import FACTORY_PROJECT, Config
from factory.processes import PROJECT_REPOSITORY
from factory.step import CannotContinue
from factory.workspace import GitFailed, run_git

MAIN = "refs/heads/main"
FETCHED_MAIN = "refs/remotes/origin/main"
# A git at work holds a lock only for moments.
SECONDS_UNTIL_LOCK_IS_OLD = 120

NOT_SET = (
    f"Its address is not set. Add {PROJECT_REPOSITORY} to the project's project.env."
)
HAS_LOGIN = (
    "Its address contains a login. Write it like https://github.com/name/repo, and "
    "put the token in GH_TOKEN."
)
OTHER_REPO = (
    "This is another repo than before, or its history was rewritten. Correct the "
    "address. A project can't move to another repo yet."
)
# What git prints, and what it means for the owner.
KNOWN_PROBLEMS = {
    r"Could not resolve|Failed to connect|Could(n't| not) connect|timed out"
    r"|Timeout was reached|Network is unreachable": (
        "It can't be reached. Check the internet connection, then start again."
    ),
    r"Authentication failed|could not read (Username|Password)": (
        "GitHub refused the token. It may be missing, expired or mistyped. Create a "
        "new one and put it in GH_TOKEN."
    ),
    r"repository '.*' not found": (
        "GitHub finds no repo at this address, or the token may not open it. Check "
        "the address, and check on GitHub that the token includes this repo."
    ),
    r"couldn't find remote ref": (
        "It has no branch named main. Create that branch on GitHub, with at least one "
        "commit."
    ),
}


def fetch_project_repository(connection: psycopg.Connection, config: Config) -> bool:
    """Bring the newest main to the work folder, or refuse the repo with a reason.

    False if the project Factory has no address, so that its code comes as before.
    """
    address = os.environ.get(PROJECT_REPOSITORY)
    if not address:
        if config.project == FACTORY_PROJECT:
            return False
        raise _refusal(config, NOT_SET)
    # Git would store the login where agents can read it.
    if "@" in address:
        raise _refusal(config, HAS_LOGIN)
    try:
        # Only the runner can read a folder that is made like this.
        with tempfile.TemporaryDirectory() as folder:
            download = Path(folder)
            _download(address, download)
            first_commit = _recognize(connection, config, download)
            # A repo is remembered only if its code also reached the work folder.
            with connection.transaction():
                ledger.remember_repository(connection, config.project, first_commit)
                _update_work_folder(config.repository, download, address)
    except GitFailed as problem:
        raise _refusal(config, _explain(problem.said, address)) from problem
    return True


def _refusal(config: Config, problem: str) -> CannotContinue:
    return CannotContinue(
        f'The repo of "{config.project}" can\'t be used yet. {problem}'
    )


def _download(address: str, folder: Path) -> None:
    run_git(folder, "init", "--quiet", "--bare")
    run_git(
        folder,
        # Work that goes on in the background would outlive the folder.
        *("fetch", "--quiet", "--no-tags", "--no-auto-maintenance"),
        *("--", address, f"{MAIN}:{MAIN}"),
    )


def _recognize(connection: psycopg.Connection, config: Config, download: Path) -> str:
    """Return the first commit to remember, or refuse the repo if it is a wrong one."""
    remembered = ledger.list_first_commits(connection)
    commits = set(run_git(download, "rev-list", MAIN).splitlines())
    own = remembered.pop(config.project, None)
    if own in commits:
        return own
    for project, first_commit in remembered.items():
        if first_commit in commits:
            raise _refusal(
                config,
                f'This is the repo of the project "{project}". Correct the address.',
            )
    if own:
        raise _refusal(config, OTHER_REPO)
    return _find_first_commit(download)


def _find_first_commit(download: Path) -> str:
    # There are several without a parent if other histories were merged.
    starts = run_git(download, "rev-list", "--max-parents=0", "--timestamp", MAIN)
    times = [start.split() for start in starts.splitlines()]
    return min((int(time), commit) for time, commit in times)[1]


def _update_work_folder(repository: Path, download: Path, address: str) -> None:
    """Make the work folder hold exactly the downloaded main. Other branches stay."""
    repository.mkdir(parents=True, exist_ok=True)
    _remove_old_locks(repository)
    # Changes nothing in a folder that already is a repo.
    run_git(repository, "init", "--quiet")
    for name, value in (
        ("url", address),
        ("fetch", "+refs/heads/*:refs/remotes/origin/*"),
    ):
        run_git(repository, "config", "--replace-all", f"remote.origin.{name}", value)
    run_git(
        repository,
        *("fetch", "--quiet", "--no-tags", str(download), f"+{MAIN}:{FETCHED_MAIN}"),
    )
    # The branch main here is set to the new one, whatever it was before.
    run_git(
        repository,
        *("checkout", "--quiet", "--force", "--no-track", "-B", "main", FETCHED_MAIN),
    )
    run_git(repository, "clean", "--quiet", "-ffdx")


def _remove_old_locks(repository: Path) -> None:
    """Remove the locks of a stopped git, but not those of a planner or run at work."""
    for lock in (repository / ".git").rglob("*.lock"):
        with suppress(FileNotFoundError):
            if time.time() - lock.stat().st_mtime > SECONDS_UNTIL_LOCK_IS_OLD:
                lock.unlink()


def _explain(said: str, address: str) -> str:
    """Say what git's words mean, without the address and the words of the server."""
    # A server can repeat anything it was sent, also the token.
    own_lines = [line for line in said.splitlines() if not line.startswith("remote:")]
    # Any other address is one that the server sent git to.
    addresses = rf"{re.escape(address)}/?|\w+://[^\s']+"
    detail = " ".join(re.sub(addresses, "the repo", "\n".join(own_lines)).split())
    for words, meaning in KNOWN_PROBLEMS.items():
        if re.search(words, detail):
            return meaning
    return f'Git said: "{detail}". Start again. If it comes back, ask Claude about it.'
