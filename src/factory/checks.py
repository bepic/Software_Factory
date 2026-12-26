"""Runs the project's own commands in a story's workspace."""

import tempfile
from pathlib import Path

from factory.processes import (
    GITHUB_SECRETS,
    LEDGER_SECRETS,
    CommandResult,
    environment_without,
    run_command,
)
from factory.reports import TestCase, UnreadableReport, read_report
from factory.step import CannotContinue, Step


def run_project_command(step: Step, command: list[str]) -> CommandResult:
    """Run a command on code an agent may have written, so without secrets."""
    return _run(step, command, [*LEDGER_SECRETS, *GITHUB_SECRETS])


def run_github_command(step: Step, command: list[str]) -> CommandResult:
    """Run a command that opens, checks or merges a pull request."""
    return _run(step, command, [*LEDGER_SECRETS])


def install(step: Step) -> None:
    result = run_project_command(step, step.config.commands.install)
    if result.exit_code != 0:
        raise CannotContinue(f"Installing failed: {result.output}")


def run_tests(step: Step, paths: list[str]) -> tuple[CommandResult, list[TestCase]]:
    """Run the given test files, or every test when none are given."""
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "report.xml"
        command = [
            part.replace("{report}", str(report)) for part in step.config.commands.test
        ]
        result = run_project_command(step, [*command, *paths])
        try:
            return result, read_report(report)
        except UnreadableReport as problem:
            raise UnreadableReport(f"{problem}\n{result.output}") from problem


def _run(step: Step, command: list[str], secrets: list[str]) -> CommandResult:
    values = {
        "{repository}": str(step.config.repository),
        "{branch}": step.workspace.branch,
        "{base_ref}": step.config.base_ref,
    }
    for name, value in values.items():
        command = [part.replace(name, value) for part in command]
    return run_command(
        command,
        step.workspace.path,
        environment_without(*secrets),
        step.config.commands.time_limit_seconds,
    )
