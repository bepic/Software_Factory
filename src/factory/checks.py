"""Runs the project's own commands, mostly in a workspace."""

import tempfile
from pathlib import Path

from factory.config import Config
from factory.processes import (
    GITHUB_SECRETS,
    LEDGER_SECRETS,
    CommandResult,
    environment_without,
    run_command,
)
from factory.reports import TestCase, UnreadableReport, read_report
from factory.step import CannotContinue
from factory.workspace import Workspace


def run_project_command(
    config: Config, workspace: Workspace, command: list[str]
) -> CommandResult:
    """Run a command on code an agent may have written, so without secrets."""
    return run_command(
        command,
        workspace.path,
        environment_without(*LEDGER_SECRETS, *GITHUB_SECRETS),
        config.commands.time_limit_seconds,
    )


def run_github_command(
    config: Config, workspace: Workspace, command: list[str], story_name: str
) -> CommandResult:
    """Run a command that opens, checks or merges a pull request."""
    values = {
        "{repository}": str(config.repository),
        "{branch}": workspace.branch,
        "{story_name}": story_name,
    }
    return run_command(
        # Only whole arguments, so that a story's name can't smuggle in another.
        [values.get(part, part) for part in command],
        workspace.path,
        environment_without(*LEDGER_SECRETS),
        config.commands.time_limit_seconds,
    )


def fetch_base(config: Config) -> None:
    """Bring the merged code up to date with GitHub."""
    result = run_command(
        config.commands.fetch,
        config.repository,
        environment_without(*LEDGER_SECRETS),
        config.commands.time_limit_seconds,
    )
    if result.exit_code != 0:
        raise CannotContinue(f"Fetching the latest code failed: {result.output}")


def install(config: Config, workspace: Workspace) -> None:
    result = run_project_command(config, workspace, config.commands.install)
    if result.exit_code != 0:
        raise CannotContinue(f"Installing failed: {result.output}")


def run_tests(
    config: Config, workspace: Workspace, paths: list[str]
) -> tuple[CommandResult, list[TestCase]]:
    """Run the given test files, or every test when none are given."""
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "report.xml"
        command = [
            part.replace("{report}", str(report)) for part in config.commands.test
        ]
        result = run_project_command(config, workspace, [*command, *paths])
        try:
            return result, read_report(report)
        except UnreadableReport as problem:
            raise UnreadableReport(f"{problem}\n{result.output}") from problem
