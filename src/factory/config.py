"""Reads the runner's settings and refuses any it doesn't know."""

import os
import tomllib
from dataclasses import MISSING, dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

AGENT_NAMES = ("planner", "architect", "test_writer", "lead", "reviewer", "examiner")
# The project whose repo holds the factory itself.
FACTORY_PROJECT = "Factory"
# Tells the test writer's own check where factory.toml is, if its project has none.
SETTINGS_PLACE = "FACTORY_SETTINGS"
# With any other setting, a project could raise its own limits or change how it merges.
PROJECT_COMMANDS = ("install", "test", "lint", "check_format")
PROJECT_AGENTS = ("test_writer", "lead")
PROJECT_LISTS = (
    "uncounted_files",
    *(f"commands.{name}" for name in PROJECT_COMMANDS),
    *(f"agents.{name}.can_change" for name in PROJECT_AGENTS),
    *(f"agents.{name}.cannot_change" for name in PROJECT_AGENTS),
)
PROJECT_SETTINGS = ("project", *PROJECT_LISTS)
# An agent must not change what judges it, whatever a project's file says.
FIXED_LOCKS = ("STANDARDS.md", ".github/*")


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
    # Where factory.toml is, if the project also has a file of its own. load_config
    # fills this in.
    settings_file: str = ""


def load_config(path: Path) -> Config:
    """Read factory.toml, and the project's own file if the environment names one."""
    config = _load_factory_settings(path)
    place = os.environ.get("FACTORY_PROJECT_SETTINGS")
    if not place:
        return replace(config, settings_file="")
    # From the folder of factory.toml, like the paths in it, so that the test writer's
    # check finds the same file although it starts in another folder.
    settings = _read_project_file((path.parent / place).absolute())
    config = replace(config, settings_file=str(path.absolute()))
    return _apply_project_settings(config, settings)


def _load_factory_settings(path: Path) -> Config:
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


def _read_project_file(path: Path) -> dict[str, Any]:
    """Return a project's settings by their full names, such as commands.test."""
    try:
        settings = _list_settings(tomllib.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise InvalidConfig(
            f"There is no settings file at {path}. "
            "Create it. README.md shows an example."
        ) from None
    # A file that isn't TOML, or not even text, raises a ValueError.
    except (OSError, ValueError) as problem:
        raise InvalidConfig(
            f"{path} can't be read: {problem}. Correct it and start again."
        ) from problem
    _refuse_wrong_names(path, settings)
    _refuse_wrong_values(path, settings)
    return settings


def _list_settings(table: dict[str, Any], place: str = "") -> dict[str, Any]:
    settings = {}
    for name, value in table.items():
        # An empty table is listed itself, or nobody would notice it.
        if isinstance(value, dict) and value:
            settings |= _list_settings(value, f"{place}{name}.")
        else:
            settings[f"{place}{name}"] = value
    return settings


def _refuse_wrong_names(path: Path, settings: dict[str, Any]) -> None:
    problems = []
    if missing := [name for name in PROJECT_SETTINGS if name not in settings]:
        them = "them" if len(missing) > 1 else "it"
        problems.append(
            f"{path} is missing: {', '.join(missing)}. "
            f"Add {them}. README.md shows an example."
        )
    # A table that belongs here, such as an empty [commands], only lacks its settings.
    unknown = [
        name
        for name in settings
        if not any(f"{known}.".startswith(f"{name}.") for known in PROJECT_SETTINGS)
    ]
    if unknown:
        problems.append(
            f"{path} has settings that a project can't change: {', '.join(unknown)}. "
            "Remove them."
        )
    if problems:
        raise InvalidConfig("\n".join(problems))


def _refuse_wrong_values(path: Path, settings: dict[str, Any]) -> None:
    for name in PROJECT_LISTS:
        value = settings[name]
        # Text would be read letter by letter, and its single * matches every file.
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise InvalidConfig(
                f'{path}: {name} must be a list of texts, such as ["src/*"].'
            )
    if not any("{report}" in part for part in settings["commands.test"]):
        raise InvalidConfig(
            f"{path}: commands.test must contain {{report}}, "
            "so that the factory can read the results."
        )
    if not isinstance(settings["project"], str):
        raise InvalidConfig(f'{path}: project must be a text, such as "Garden".')
    if settings["project"] == FACTORY_PROJECT:
        raise InvalidConfig(
            f"{path} names the project {FACTORY_PROJECT}, which uses only "
            "factory.toml. Name another project."
        )


def _apply_project_settings(config: Config, settings: dict[str, Any]) -> Config:
    """Replace what belongs to the project, but only add its locks."""
    commands = {name: settings[f"commands.{name}"] for name in PROJECT_COMMANDS}
    agents = {
        name: replace(
            config.agents[name],
            can_change=settings[f"agents.{name}.can_change"],
            cannot_change=[
                *config.agents[name].cannot_change,
                *settings[f"agents.{name}.cannot_change"],
                *FIXED_LOCKS,
            ],
        )
        for name in PROJECT_AGENTS
    }
    return replace(
        config,
        project=settings["project"],
        uncounted_files=settings["uncounted_files"],
        commands=replace(config.commands, **commands),
        agents=config.agents | agents,
    )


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
