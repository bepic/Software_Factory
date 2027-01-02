"""Checks new tests. The factory decides with it, and the test writer can try it."""

import os
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from factory.checks import find_style_problems, open_workspace, run_tests
from factory.config import SETTINGS_PLACE, Config, InvalidConfig, load_config
from factory.reports import (
    NO_TEST_FAILS,
    TestCase,
    UnreadableReport,
    explain_bad_first_failure,
)
from factory.workspace import GitFailed, Workspace

NO_TEST_WRITTEN = "No test was written"


def main() -> None:
    """Check the tests in the current folder, as a help for the test writer."""
    # Only a project with its own file is told a place. Factory's is in this folder.
    settings = Path(os.environ.get(SETTINGS_PLACE, "factory.toml"))
    try:
        # It already runs as the agents' user. Switching to that user again would be
        # refused, and the clean-up afterwards would stop the test writer itself.
        config = replace(load_config(settings), agent_user="")
        problems = _try_check(config, open_workspace(config, Path.cwd().name))
    # A file that isn't TOML raises a ValueError.
    except (OSError, ValueError, InvalidConfig, GitFailed) as problem:
        sys.exit(f"The check itself failed: {problem}")
    if problems:
        print(f"{len(problems)} problem{'s' if len(problems) > 1 else ''}:")
        for problem in problems:
            print(f"- {problem}")
        sys.exit(1)
    print("No problems found. The factory checks again after you answer.")


def check_new_tests(
    config: Config,
    workspace: Workspace,
    paths: list[str],
    may_pass: Callable[[TestCase], bool],
) -> tuple[list[str], list[TestCase]]:
    """Return the problems of new or changed test files, and the tests in them."""
    if not paths:
        # Files were only deleted. With none to name, all existing tests would run.
        return [NO_TEST_FAILS], []
    try:
        _, cases = run_tests(config, workspace, paths)
    except UnreadableReport as problem:
        return [str(problem)], []
    problems = explain_bad_first_failure(cases, may_pass)
    return problems + find_style_problems(config, workspace), cases


def _try_check(config: Config, workspace: Workspace) -> list[str]:
    """Return the problems, and point out what only the factory can judge."""
    changes = workspace.list_uncommitted()
    if not changes:
        return [NO_TEST_WRITTEN]
    older = [path for path, status in changes.items() if status in ("M", "T")]

    def passes_in_older_file(case: TestCase) -> bool:
        return case.outcome == "passed" and any(_is_in(case, path) for path in older)

    paths = list(workspace.hash_files(list(changes)))
    problems, cases = check_new_tests(config, workspace, paths, passes_in_older_file)
    for case in filter(passes_in_older_file, cases):
        print(
            f"{case.name} already passes. "
            "That is right only if it did so before your change."
        )
    return problems


def _is_in(case: TestCase, path: str) -> bool:
    """Say whether a test is in a file. Its name starts with the file's module."""
    module = path.removesuffix(".py").replace("/", ".")
    return case.name.startswith((f"{module}::", f"{module}."))


if __name__ == "__main__":
    main()
