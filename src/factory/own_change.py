"""Notices when the factory starts with other files of its own, and names the change."""

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import psycopg

from factory import ledger
from factory.config import FACTORY_PROJECT, Config
from factory.workspace import run_git

OWN_FILES = ("factory.toml", "pyproject.toml", "uv.lock", "agents", "src")
# These only make the status page, so they can't give a story trouble. docs/v1.md
# lists them too.
PAGE_FILES = (
    "src/factory/factory_sentences.py",
    "src/factory/plan_left.py",
    "src/factory/since_change.py",
    "src/factory/status.py",
    "src/factory/status_page.py",
    "src/factory/step_names.py",
    "src/factory/trouble.py",
)
NOT_IN_GIT = "A change that isn't in git"
# How GitHub words a merge. The title of the pull request comes last.
MERGED_PULL_REQUEST = re.compile(r"Merge pull request #\d+ from \S+\n\n(.+)")


def record_own_change(
    connection: psycopg.Connection, config: Config, folder: Path
) -> None:
    """Record a change if the files in the factory's folder aren't the last ones."""
    files = _hash_files(folder)
    listing = json.dumps(sorted(files.items()))
    fingerprint = hashlib.sha256(listing.encode()).hexdigest()
    changes = ledger.list_factory_changes(connection)
    if changes and changes[0]["fingerprint"] == fingerprint:
        return
    commit, name = None, None
    try:
        # The repo of another project doesn't hold the factory's own changes.
        if config.project == FACTORY_PROJECT:
            commit, name = _find_origin(config, files, changes)
    except Exception as problem:  # A name is never worth stopping the factory for.
        print(f"Found no name for the factory's change: {problem}", file=sys.stderr)
    ledger.record_factory_change(connection, fingerprint, commit, name)


def _hash_files(folder: Path) -> dict[str, str]:
    """Hash the factory's own files in the way git does."""
    hashes = {}
    for own in OWN_FILES:
        for path in [folder / own, *(folder / own).rglob("*")]:
            name = path.relative_to(folder).as_posix()
            if path.is_file() and _counts(name):
                content = path.read_bytes()
                blob = b"blob %d\0" % len(content) + content
                hashes[name] = hashlib.sha1(blob, usedforsecurity=False).hexdigest()
    return hashes


def _counts(path: str) -> bool:
    # Python writes its compiled files there by itself.
    return path not in PAGE_FILES and "__pycache__" not in path.split("/")


def _find_origin(
    config: Config, files: dict[str, str], changes: list[dict[str, Any]]
) -> tuple[str | None, str]:
    """Return the newest commit on the main branch with these files, and its name."""
    commits = _list_commits(config)
    order = [commit for commit, _ in commits]
    for position, (commit, message) in enumerate(commits):
        if _read_files(config, commit) == files:
            name = _read_title(message)
            known = next((c["commit_sha"] for c in changes if c["commit_sha"]), None)
            others = order.index(known) - position - 1 if known in order else 0
            return commit, f"{name} and {others} more" if others > 0 else name
    return None, NOT_IN_GIT


def _list_commits(config: Config) -> list[tuple[str, str]]:
    """List what changed the factory's own files on the main branch, newest first.

    A merged pull request is one entry, because only first parents are followed.
    """
    log = run_git(
        config.repository,
        *("log", "--first-parent", "-z", "--format=%H%n%B", config.base_ref, "--"),
        *OWN_FILES,
        *(f":(exclude){path}" for path in PAGE_FILES),
    )
    entries = [entry.partition("\n") for entry in log.split("\0") if entry]
    return [(commit, message) for commit, _, message in entries]


def _read_files(config: Config, commit: str) -> dict[str, str]:
    """Return the hash of each of the factory's own files in a commit."""
    listing = run_git(
        config.repository, "ls-tree", "-r", "-z", commit, "--", *OWN_FILES
    )
    entries = [entry.partition("\t") for entry in listing.split("\0") if entry]
    # What stands before the path is its mode, type and hash.
    return {path: facts.split()[2] for facts, _, path in entries if _counts(path)}


def _read_title(message: str) -> str:
    # Git can keep empty lines at the start of a message.
    text = message.strip()
    merged = MERGED_PULL_REQUEST.match(text)
    return merged[1] if merged else text.splitlines()[0]
