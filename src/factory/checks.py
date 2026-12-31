"""Runs the project's own commands, mostly in a workspace."""

import shutil
import tempfile
from pathlib import Path

from factory.config import Config
from factory.processes import (
    AGENT_SIGN_INS,
    LEDGER_SECRETS,
    CommandResult,
    environment_for_agents,
    environment_without,
    run_command,
)
from factory.reports import TestCase, UnreadableReport, read_report
from factory.step import CannotContinue
from factory.workspace import Workspace


def open_workspace(config: Config, name: str) -> Workspace:
    return Workspace(config.repository, config.worktrees, name, config.agent_user)


def run_project_command(
    config: Config, workspace: Workspace, command: list[str]
) -> CommandResult:
    """Run a command on code an agent may have written, so without secrets."""
    return run_command(
        command,
        workspace.path,
        environment_for_agents(config.agent_user),
        config.commands.time_limit_seconds,
        config.agent_user,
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
        # Never in the workspace, where an agent could have planted settings for git.
        config.repository,
        environment_without(*LEDGER_SECRETS, *AGENT_SIGN_INS),
        config.commands.time_limit_seconds,
    )


def fetch_base(config: Config) -> None:
    """Bring the merged code up to date with GitHub."""
    result = run_command(
        config.commands.fetch,
        config.repository,
        environment_without(*LEDGER_SECRETS, *AGENT_SIGN_INS),
        config.commands.time_limit_seconds,
    )
    if result.exit_code != 0:
        raise CannotContinue(f"Fetching the latest code failed: {result.output}")


def install(config: Config, workspace: Workspace) -> None:
    result = run_project_command(config, workspace, config.commands.install)
    if result.exit_code != 0:
        raise CannotContinue(f"Installing failed: {result.output}")


def find_style_problems(config: Config, workspace: Workspace) -> list[str]:
    """Run the linter and the format check."""
    problems = []
    for name, command in (
        ("linter", config.commands.lint),
        ("format check", config.commands.check_format),
    ):
        result = run_project_command(config, workspace, command)
        if result.exit_code != 0:
            problems.append(f"The {name} failed: {result.output}")
    return problems


def run_tests(
    config: Config, workspace: Workspace, paths: list[str]
) -> tuple[CommandResult, list[TestCase]]:
    """Run the given test files, or every test when none are given."""
    with tempfile.TemporaryDirectory() as directory:
        if config.agent_user:
            shutil.chown(directory, config.agent_user)
        report = Path(directory) / "report.xml"
        command = [
            part.replace("{report}", str(report)) for part in config.commands.test
        ]
        result = run_project_command(config, workspace, [*command, *paths])
        try:
            return result, read_report(report)
        except UnreadableReport as problem:
            raise UnreadableReport(f"{problem}\n{result.output}") from problem
