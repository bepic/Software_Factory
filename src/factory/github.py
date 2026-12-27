"""Opens, checks and merges a story's pull request with the gh command."""

import argparse
import json
import subprocess
import sys
import time

CHECKS_FAILED = 1
# Any other code tells the runner that the lead can't fix this.
CANNOT_TELL = 2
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
    run("git", "push", "origin", f"HEAD:refs/heads/{arguments.branch}")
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
    commit = run("git", "rev-parse", "HEAD").strip()
    wait_for_checks_to_appear(branch, commit)
    # This exits with an error when a check fails, so look at the list instead.
    subprocess.run(
        ["gh", "pr", "checks", branch, "--watch"], capture_output=True, check=False
    )
    checks = read_checks(branch)
    if any(check["bucket"] == "pending" for check in checks):
        raise GithubFailed("The checks did not finish")
    failed = [check for check in checks if check["bucket"] in ("fail", "cancel")]
    if failed:
        print("Failed:", ", ".join(check["name"] for check in failed))
        print(read_failure_logs(commit))
        sys.exit(CHECKS_FAILED)


def wait_for_checks_to_appear(branch: str, commit: str) -> None:
    deadline = time.monotonic() + SECONDS_FOR_CHECKS_TO_APPEAR
    while time.monotonic() < deadline:
        # GitHub shows the previous commit's checks until it notices the push.
        head = json.loads(run("gh", "pr", "view", branch, "--json", "headRefOid"))
        if head["headRefOid"] == commit and read_checks(branch):
            return
        time.sleep(SECONDS_BETWEEN_LOOKS)
    raise GithubFailed(
        "No checks started on the pull request. The project needs tests that run on "
        "every pull request."
    )


def read_checks(branch: str) -> list[dict[str, str]]:
    result = subprocess.run(
        ["gh", "pr", "checks", branch, "--json", "name,bucket"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.stdout.strip():
        return json.loads(result.stdout)
    if "no checks reported" in result.stderr:
        return []
    raise GithubFailed(f"gh pr checks: {result.stderr.strip()}")


def read_failure_logs(commit: str) -> str:
    runs = json.loads(
        run(
            *("gh", "run", "list", "--commit", commit),
            *("--status", "failure", "--json", "databaseId"),
        )
    )
    logs = [
        run("gh", "run", "view", str(r["databaseId"]), "--log-failed") for r in runs
    ]
    return "\n".join(logs)


def merge_pull_request(branch: str, base: str) -> None:
    commit = run("git", "rev-parse", "HEAD").strip()
    # Refuses if anything was pushed after the reviewed commit.
    run("gh", "pr", "merge", branch, "--merge", "--match-head-commit", commit)
    run("git", "fetch", "origin", base)
    run("git", "push", "origin", "--delete", branch)


def run(*command: str) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as problem:
        raise GithubFailed(f"{command[0]} did not start: {problem}") from problem
    if result.returncode != 0:
        raise GithubFailed(f"{' '.join(command[:3])}: {result.stderr.strip()}")
    return result.stdout


if __name__ == "__main__":
    main()
