"""Starts outside commands, and makes sure they and their children stop."""

import json
import os
import pwd
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any

from factory.claude_allowance import read_allowance
from factory.clock import AwakeClock
from factory.in_short import find_usable_sentence
from factory.ledger import AllowanceReport, ClaudeLimit, ToolCall, Usage

OUTPUT_KEPT = 4000
SECONDS_TO_EXIT = 10
# The code a shell gives for a command it can't find.
COULD_NOT_START = 127
# The status page recognizes the cost limit by these words, so they can't change.
COST_LIMIT_REACHED = "Spent $"

# These let their holder approve work, act as the runner or read every project's work.
LEDGER_SECRETS = (
    "FACTORY_ADMIN_PASSWORD",
    "FACTORY_ADMIN_URL",
    "FACTORY_AGENT_URL",
    "FACTORY_OWNER_URL",
    "FACTORY_RUNNER_URL",
)
# These let their holder push or merge.
GITHUB_SECRETS = ("GH_TOKEN", "GITHUB_TOKEN")
# An agent gets the one its own tool needs. The project's commands get none.
AGENT_SIGN_INS = ("CLAUDE_CODE_OAUTH_TOKEN", "OPENCODE_AUTH_CONTENT")
# The address of the project's repo. The factory's own tests would try to use it.
PROJECT_REPOSITORY = "FACTORY_PROJECT_REPOSITORY"

VERDICTS = ("passed", "failed", "ask_owner")


class LimitReached(Exception):
    """The agent was stopped at its time limit or cost cap."""


class UnusableAnswer(Exception):
    """The agent crashed or said something the runner doesn't recognize."""


class MissingAnswer(UnusableAnswer):
    """The agent ended without an answer."""


class ClaudeLimitReached(MissingAnswer):
    """The agent ended without an answer because of a limit of the Claude plan."""

    def __init__(self, reason: str, limit: ClaudeLimit) -> None:
        super().__init__(reason)
        self.limit = limit


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    output: str


@dataclass(frozen=True)
class Answer:
    """What an agent reports at the end of its run."""

    verdict: str
    reason: str
    problems: list[str]
    # One sentence for the owner. None if the agent gave none that can be shown.
    in_short: str | None


@dataclass(frozen=True)
class Listener:
    """Where an agent's usage, tool calls and allowance reports go while it runs."""

    on_usage: Callable[[Usage], None]
    on_tool_call: Callable[[ToolCall], None]
    on_allowance: Callable[[AllowanceReport], None]


@dataclass(frozen=True)
class AgentCommand:
    command: list[str]
    directory: Path
    environment: dict[str, str]
    # Whose rights the agent has. Empty means the runner's own.
    user: str
    time_limit_seconds: float
    cost_cap_usd: Decimal
    # Notes the process on disk, so a restarted runner can stop a leftover one.
    process_file: Path


def environment_without(*names: str) -> dict[str, str]:
    # The runner's own virtual environment must not leak into the project's.
    hidden = {*names, "VIRTUAL_ENV"}
    return {name: value for name, value in os.environ.items() if name not in hidden}


def environment_for_agents(user: str, sign_in: str = "") -> dict[str, str]:
    """The environment for an agent, or for code that an agent may have written."""
    unused = [name for name in AGENT_SIGN_INS if name != sign_in]
    environment = environment_without(
        *LEDGER_SECRETS, *GITHUB_SECRETS, *unused, PROJECT_REPOSITORY
    )
    if user:
        environment |= {"HOME": pwd.getpwnam(user).pw_dir, "USER": user}
    return environment


def run_command(
    command: list[str],
    directory: Path,
    environment: dict[str, str],
    time_limit_seconds: float,
    user: str = "",
) -> CommandResult:
    """Run a command to its end. A timeout counts as a failure."""
    # Files rather than pipes: a leftover child holding a pipe would hang us.
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(
                command,
                cwd=directory,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                **_rights_of(user),
            )
        except OSError as problem:
            return CommandResult(COULD_NOT_START, str(problem))
        try:
            with _time_limit(process, time_limit_seconds) as timed_out:
                exit_code = process.wait()
        finally:
            _stop_group(process)
            _stop_everything_of(user)
        # It may have ended well just before it would have been stopped.
        is_stopped = timed_out.is_set() and exit_code != 0
        note = f"\nStopped after {time_limit_seconds} seconds." if is_stopped else ""
        return CommandResult(exit_code, _read_end(output) + note)


def run_agent[Reply](
    agent: AgentCommand,
    task: dict[str, Any],
    parse_answer: Callable[[Any], Reply],
    listener: Listener,
) -> Reply:
    """Run an agent and return its answer.

    The agent reads its task as JSON from standard input. It writes one JSON
    object per line: any number of {"usage": {...}} with its totals so far,
    {"tool_call": {...}} for each finished call and {"allowance": {...}} with how
    full Claude says the allowance is, then one {"answer": {...}}, or
    {"limit": {...}} if a Claude limit left it without an answer.
    """
    with tempfile.TemporaryFile() as task_file, tempfile.TemporaryFile() as errors:
        task_file.write(json.dumps(task).encode())
        task_file.seek(0)
        try:
            process = subprocess.Popen(
                agent.command,
                cwd=agent.directory,
                env=agent.environment,
                stdin=task_file,
                stdout=subprocess.PIPE,
                stderr=errors,
                start_new_session=True,
                **_rights_of(agent.user),
            )
        except OSError as problem:
            raise UnusableAnswer(f"The agent did not start: {problem}") from problem
        try:
            agent.process_file.write_text(
                json.dumps({"id": process.pid, "started": _start_time(process.pid)})
            )
            with _time_limit(process, agent.time_limit_seconds) as timed_out:
                answer = _read_answer(
                    process.stdout, agent.cost_cap_usd, parse_answer, listener
                )
                exit_code = _wait_for_exit(process) if answer else process.wait()
            if timed_out.is_set() and answer is None:
                raise LimitReached(f"Stopped after {agent.time_limit_seconds} seconds")
        finally:
            _stop_group(process)
            _stop_everything_of(agent.user)
            process.stdout.close()
            agent.process_file.unlink(missing_ok=True)
        if answer is None or isinstance(answer, ClaudeLimit):
            reason = f"Exit code {exit_code}, answer missing. {_read_end(errors)}"
            if answer is None:
                raise MissingAnswer(reason)
            raise ClaudeLimitReached(reason, answer)
        if exit_code != 0:
            raise UnusableAnswer(
                f"Exit code {exit_code}, answer given. {_read_end(errors)}"
            )
        return answer


def stop_leftover_agent(process_file: Path, user: str) -> None:
    """Stop an agent that outlived the runner that started it."""
    try:
        leftover = json.loads(process_file.read_text())
    except ValueError:
        # The runner died while writing the file. The agent's user still finds it.
        leftover = {"started": ""}
    # The number may since have gone to an unrelated process.
    if leftover["started"] and _start_time(leftover["id"]) == leftover["started"]:
        os.killpg(leftover["id"], signal.SIGKILL)
    _stop_everything_of(user)
    process_file.unlink()


def parse_verdict(value: Any) -> Answer:
    in_short = None
    if isinstance(value, dict):
        in_short = find_usable_sentence(value.get("in_short"))
        # Left out below, because a refusal quotes the answer where agents can read it.
        value = {name: value[name] for name in value if name != "in_short"}
    if not isinstance(value, dict) or value.keys() != {"verdict", "reason", "problems"}:
        raise UnusableAnswer(f"Unknown answer: {value}")
    problems = value["problems"]
    if (
        value["verdict"] not in VERDICTS
        or not isinstance(value["reason"], str)
        or not value["reason"].strip()
        or not isinstance(problems, list)
        or not all(isinstance(problem, str) for problem in problems)
    ):
        raise UnusableAnswer(f"Unknown answer: {value}")
    return Answer(**value, in_short=in_short)


def parse_usage(value: Any) -> Usage:
    names = {field.name for field in fields(Usage)}
    if not isinstance(value, dict) or not value.keys() <= names:
        raise UnusableAnswer(f"Unknown usage: {value}")
    return Usage(**{name: _parse_amount(name, value[name]) for name in value})


def _parse_amount(name: str, value: Any) -> Any:
    if value is None or (name == "usage_limit_hit" and isinstance(value, str)):
        return value
    is_number = isinstance(value, int | float | str) and not isinstance(value, bool)
    if name.endswith("_usd") and is_number:
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            amount = Decimal("NaN")
        if amount.is_finite() and amount >= 0:
            return amount
    if name.endswith("_tokens") and type(value) is int and value >= 0:
        return value
    raise UnusableAnswer(f"Unknown usage: {name} is {value!r}")


def _read_answer[Reply](
    lines: IO[bytes],
    cost_cap_usd: Decimal,
    parse_answer: Callable[[Any], Reply],
    listener: Listener,
) -> Reply | ClaudeLimit | None:
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            raise UnusableAnswer(f"Not JSON: {line[:200]!r}") from None
        match event:
            case {"answer": answer, **others} if not others:
                return parse_answer(answer)
            case {"limit": limit, **others} if not others:
                return _parse_limit(limit)
            case {"tool_call": call, **others} if not others:
                listener.on_tool_call(_parse_tool_call(call))
            case {"allowance": windows, **others} if not others:
                _pass_on_allowance(windows, listener)
            case {"usage": value, **others} if not others:
                usage = parse_usage(value)
                listener.on_usage(usage)
                _refuse_overspending(usage, cost_cap_usd)
            case _:
                raise UnusableAnswer(f"Unknown event: {line[:200]!r}")
    return None


def _pass_on_allowance(windows: Any, listener: Listener) -> None:
    report = read_allowance(windows)
    if report is not None:
        listener.on_allowance(report)


def _parse_limit(value: Any) -> ClaudeLimit:
    match value:
        case {
            "kind": str() | None as kind,
            "resets_at": int() | float() | None as resets_at,
            **others,
        } if not others:
            return ClaudeLimit(kind, resets_at)
    raise UnusableAnswer(f"Unknown limit: {value}")


def _parse_tool_call(value: Any) -> ToolCall:
    match value:
        case {
            "tool": str(tool),
            "target": str(target),
            "result_characters": int(size),
            "failed": bool(failed),
            **others,
        } if tool and size >= 0 and not others:
            return ToolCall(tool, target.replace("\0", ""), size, failed)
    raise UnusableAnswer(f"Unknown tool call: {value}")


def _refuse_overspending(usage: Usage, cost_cap_usd: Decimal) -> None:
    cost = usage.charged_cost_usd
    if cost is None:
        cost = usage.estimated_cost_usd
    if cost is not None and cost >= cost_cap_usd:
        raise LimitReached(
            f"{COST_LIMIT_REACHED}{cost}, which reaches the cap of ${cost_cap_usd}"
        )


@contextmanager
def _time_limit(process: subprocess.Popen, seconds: float) -> Iterator[threading.Event]:
    """Stop a process after this many seconds. Time asleep doesn't count."""
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        _kill_group(process)

    with AwakeClock(seconds, stop):
        yield timed_out


def _wait_for_exit(process: subprocess.Popen) -> int:
    try:
        return process.wait(SECONDS_TO_EXIT)
    except subprocess.TimeoutExpired:
        # It has answered, so a slow exit doesn't spoil the work.
        return 0


def _stop_group(process: subprocess.Popen) -> None:
    # Children can outlive the command and go on changing files.
    _kill_group(process)
    process.wait()


def _kill_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # Nothing is left. macOS reports a group of finished processes this way.
        return


def _rights_of(user: str) -> dict[str, Any]:
    if not user:
        return {}
    group = pwd.getpwnam(user).pw_gid
    return {"user": user, "group": group, "extra_groups": []}


def _stop_everything_of(user: str) -> None:
    """Stop what left its group, so nothing changes files while they are checked."""
    if not user:
        return
    owner = pwd.getpwnam(user).pw_uid
    # Again until none are left, because a process can start another meanwhile.
    while running := list(_list_processes(owner)):
        for number in running:
            with suppress(ProcessLookupError):
                os.kill(number, signal.SIGKILL)
        time.sleep(0.01)


def _list_processes(owner: int) -> Iterator[int]:
    for folder in Path("/proc").glob("[0-9]*"):
        # A process can end while we look at it.
        with suppress(FileNotFoundError, ProcessLookupError):
            status = (folder / "status").read_text()
            is_finished = "\nState:\tZ" in status
            if folder.stat().st_uid == owner and not is_finished:
                yield int(folder.name)


def _start_time(process_id: int) -> str:
    return subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(process_id)],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()


def _read_end(file: IO[bytes]) -> str:
    size = file.seek(0, os.SEEK_END)
    file.seek(max(0, size - OUTPUT_KEPT))
    # Postgres can't store a null character.
    return file.read().decode(errors="replace").replace("\0", "")
