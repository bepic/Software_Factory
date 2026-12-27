"""Opens, checks and merges a story's pull request with the gh command."""

import argparse
import json
import subprocess
import sys
import time
from typing import Any

from factory.failed_checks import describe_failed_checks
from factory.processes import OUTPUT_KEPT

CHECKS_FAILED = 1
# Any other code tells the runner that the lead can't fix this.
CANNOT_TELL = 2
PASSED = ("success", "skipped", "neutral")
SECONDS_FOR_CHECKS_TO_APPEAR = 120
SECONDS_BETWEEN_LOOKS = 5


class GithubFailed(Exception):
    """git or gh refused, for a reason outside the story."""


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory-github")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("open", "check", "merge"):
        command = commands.add_parser(name)
        command.add_argument("branch")
        if name != "check":
            command.add_argument("--base", default="main")
        if name == "open":
            command.add_argument("--title", required=True)
    arguments = parser.parse_args()
    try:
        match arguments.command:
            case "open":
                print(open_pull_request(arguments))
            case "check":
                check_pull_request(arguments.branch)
            case "merge":
                merge_pull_request(arguments.branch, arguments.base)
    except GithubFailed as problem:
        print(problem, file=sys.stderr)
        sys.exit(CANNOT_TELL)


def open_pull_request(arguments: argparse.Namespace) -> str:
    """Push the branch and return the address of its pull request."""
    branch = f"refs/heads/{arguments.branch}"
    run("git", "push", "origin", f"{branch}:{branch}")
    if address := find_pull_request(arguments.branch):
        return address
    return run(
        *("gh", "pr", "create", "--head", arguments.branch),
        *("--base", arguments.base, "--title", arguments.title),
        *("--body", "Built by the software factory."),
    ).strip()


def find_pull_request(branch: str) -> str | None:
    found = json.loads(
        run(
            *("gh", "pr", "list", "--head", branch, "--state", "open"),
            *("--json", "url"),
        )
    )
    return found[0]["url"] if found else None


def check_pull_request(branch: str) -> None:
    """Wait for the checks, and stop with the failing ones' output if any fail."""
    checks = wait_for_checks(find_head(branch))
    failed = [check for check in checks if check["conclusion"] not in PASSED]
    if failed:
        logs = [(check["name"], read_failed_log(check)) for check in failed]
        print(describe_failed_checks(logs, OUTPUT_KEPT), end="")
        sys.exit(CHECKS_FAILED)


def read_failed_log(check: dict[str, Any]) -> str:
    return run("gh", "run", "view", str(check["databaseId"]), "--log-failed")


def wait_for_checks(commit: str) -> list[dict[str, Any]]:
    """Wait until every GitHub Actions run for a commit is finished.

    `gh pr checks` would also show other services' checks, but it needs a right
    that a token limited to one repository can't have.
    """
    deadline = time.monotonic() + SECONDS_FOR_CHECKS_TO_APPEAR
    while True:
        checks = json.loads(
            run(
                *("gh", "run", "list", "--commit", commit),
                *("--json", "databaseId,name,status,conclusion"),
            )
        )
        if checks and all(check["status"] == "completed" for check in checks):
            return checks
        if not checks and time.monotonic() > deadline:
            raise GithubFailed(
                "No checks started on the pull request. The project needs tests that "
                "GitHub Actions runs on every pull request."
            )
        time.sleep(SECONDS_BETWEEN_LOOKS)


def find_head(branch: str) -> str:
    return run("git", "rev-parse", "--verify", f"refs/heads/{branch}").strip()


def merge_pull_request(branch: str, base: str) -> None:
    commit = find_head(branch)
    # Refuses if anything was pushed after the reviewed commit.
    run("gh", "pr", "merge", branch, "--merge", "--match-head-commit", commit)
    run("git", "fetch", "origin", base)
    run("git", "push", "origin", "--delete", branch)


def run(*command: str) -> str:
    try:
        # A log can hold any bytes, and one broken character must not hide the rest.
        result = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as problem:
        raise GithubFailed(f"{command[0]} did not start: {problem}") from problem
    if result.returncode != 0:
        raise GithubFailed(f"{' '.join(command[:3])}: {result.stderr.strip()}")
    return result.stdout


if __name__ == "__main__":
    main()
