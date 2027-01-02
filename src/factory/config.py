"""Reads the runner's settings and refuses any it doesn't know."""

import tomllib
from dataclasses import MISSING, dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

AGENT_NAMES = ("planner", "architect", "test_writer", "lead", "reviewer", "examiner")
# The project whose repo holds the factory itself.
FACTORY_PROJECT = "Factory"


class InvalidConfig(Exception):
    """The settings file is missing something or has something unknown."""


@dataclass(frozen=True)
class AgentSettings:
    """How to start one agent, and what it may change.

    {model}, {cost_cap_usd} and {settings_folder} are filled in in the command.
    """

    tool: str
    model: str
    billing: str
    # The environment variable that signs its tool in.
    sign_in: str
    command: list[str]
    time_limit_seconds: float
    cost_cap_usd: Decimal
    # Patterns where * also matches slashes, so "src/*" covers every depth.
    can_change: list[str]
    cannot_change: list[str]


@dataclass(frozen=True)
class CommandSettings:
    """The project's own commands.

    The test command must write a JUnit XML report to {report}, and accept test
    files as arguments. In the pull request commands, the arguments {repository},
    {branch} and {story_name} are filled in. The check command exits with 1 when
    checks fail, and with another code when it can't tell.
    """

    fetch: list[str]
    install: list[str]
    test: list[str]
    lint: list[str]
    check_format: list[str]
    warn_about_sizes: list[str]
    open_pull_request: list[str]
    check_pull_request: list[str]
    merge: list[str]
    time_limit_seconds: float


@dataclass(frozen=True)
class Config:
    runner_name: str
    repository: Path
    worktrees: Path
    base_ref: str
    # The user that agents and the project's commands run as, so that they can't
    # reach what only the runner may. Empty means no separation.
    agent_user: str
    status_page: Path
    # Where the owner opens the page.
    status_address: str
    max_changed_lines: int
    uncounted_files: list[str]
    commands: CommandSettings
    agents: dict[str, AgentSettings]
    # The one project in the ledger that a start works for.
    project: str = FACTORY_PROJECT


def load_config(path: Path) -> Config:
    with path.open("rb") as file:
        values = tomllib.load(file, parse_float=Decimal)
    agents = values.get("agents")
    if not isinstance(agents, dict) or set(agents) != set(AGENT_NAMES):
        raise InvalidConfig(f"[agents] must name exactly: {', '.join(AGENT_NAMES)}")
    values["agents"] = {
        name: _fill_in(
            _build(AgentSettings, settings, f"agents.{name}"), path.resolve().parent
        )
        for name, settings in agents.items()
    }
    values["commands"] = _build(CommandSettings, values.get("commands"), "commands")
    for name in ("repository", "worktrees", "status_page"):
        if name in values:
            values[name] = (path.parent / values[name]).resolve()
    return _build(Config, values, "the settings file")


def _fill_in(settings: AgentSettings, folder: Path) -> AgentSettings:
    command = [
        part.replace("{model}", settings.model)
        .replace("{cost_cap_usd}", str(settings.cost_cap_usd))
        .replace("{settings_folder}", str(folder))
        for part in settings.command
    ]
    return replace(settings, command=command)


def _build[Settings](
    settings_type: type[Settings], values: Any, place: str
) -> Settings:
    if not isinstance(values, dict):
        raise InvalidConfig(f"{place} is missing")
    fields = settings_type.__dataclass_fields__
    if unknown := values.keys() - fields.keys():
        raise InvalidConfig(f"{place} has unknown settings: {sorted(unknown)}")
    required = {name for name, field in fields.items() if field.default is MISSING}
    if missing := required - values.keys():
        raise InvalidConfig(f"{place} is missing settings: {sorted(missing)}")
    return settings_type(**values)
