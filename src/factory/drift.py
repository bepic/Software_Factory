"""Flags where a project's stories don't match git, and why its repo can't be used."""

import re
from typing import Any

import psycopg

from factory import ledger
from factory.config import Config
from factory.workspace import GitFailed, contains_commit, find_commit, run_git

STORY_BRANCH = re.compile(r"story-(\d+)")


def compare_with_git(connection: psycopg.Connection, config: Config) -> None:
    """Flag every mismatch, and clear the flags of those that are gone."""
    stories = ledger.list_story_states(connection, config.project)
    branches = _list_story_branches(config)
    found = []
    for story in stories:
        # A job in progress is ahead of the ledger until it is recorded.
        if story["in_progress"] or story["commit_sha"] is None:
            continue
        # Git here only has the repo that the project uses now.
        if story["is_in_forgotten_repo"]:
            continue
        branch_commit = branches.get(story["story_id"])
        found += [
            {"story_id": story["story_id"], "detail": detail}
            for detail in _find_mismatches(config, story, branch_commit)
        ]
    known = {story["story_id"] for story in stories}
    found += [
        {"story_id": None, "detail": f"Branch story-{story_id} belongs to no story"}
        for story_id in branches
        if story_id not in known
    ]
    ledger.record_drift(connection, found, config.project)


def flag_unusable_repository(
    connection: psycopg.Connection, project: str, problems: list[str]
) -> None:
    """Flag why a project's repo can't be used, in place of the reasons from before."""
    # Without the repo, nobody can tell whether the mismatches are gone.
    found = ledger.list_mismatches(connection, project)
    found += [{"story_id": None, "detail": problem} for problem in problems]
    ledger.record_drift(connection, found, project)


def _find_mismatches(
    config: Config, story: dict[str, Any], branch_commit: str | None
) -> list[str]:
    commit = story["commit_sha"]
    try:
        find_commit(config.repository, commit)
    except GitFailed:
        return [f"Commit {commit[:10]} is in the ledger but not in git"]
    is_merged = contains_commit(config.repository, config.base_ref, commit)
    if story["merged"] and not is_merged:
        return [f"The ledger says merged, but {config.base_ref} lacks {commit[:10]}"]
    if story["finished"]:
        return []
    problems = []
    # Before the build, a story's commit is one that was already merged.
    if is_merged and story["built"] and not story["merging"]:
        problems.append(
            f"{config.base_ref} already has this story's work, which the ledger "
            f"doesn't expect at this stage"
        )
    if branch_commit not in (None, commit):
        problems.append(
            f"Branch story-{story['story_id']} is at {branch_commit[:10]}, but the "
            f"ledger says {commit[:10]}. Move or delete the branch to go on."
        )
    return problems


def _list_story_branches(config: Config) -> dict[int, str]:
    rows = run_git(
        config.repository,
        *("for-each-ref", "--format=%(refname:short) %(objectname)"),
        "refs/heads/story-*",
    )
    branches = {}
    for row in rows.splitlines():
        name, commit = row.split()
        if match := STORY_BRANCH.fullmatch(name):
            branches[int(match.group(1))] = commit
    return branches
