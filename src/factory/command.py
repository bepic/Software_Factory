"""The factory command."""

import argparse
import os
import signal
import sys
from pathlib import Path

from factory import ledger
from factory.config import InvalidConfig, load_config
from factory.ledger import NotInLedger
from factory.migrate import LoginAddresses, UnsafeServer, set_up_ledger
from factory.planning import hold_conversation
from factory.runner import RunnerNameTaken, run_until_idle


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the ledger database")
    run = commands.add_parser("run", help="do every queued job, then stop")
    plan = commands.add_parser("plan", help="shape the next piece of work")
    plan.add_argument("workstream", help="what its cost counts towards")
    register = commands.add_parser("register", help="add a person or a workstream")
    register.add_argument("kind", choices=["person", "workstream", "project"])
    register.add_argument("name")
    for command in (run, plan):
        command.add_argument("--config", type=Path, default=Path("factory.toml"))
    arguments = parser.parse_args()
    try:
        match arguments.command:
            case "migrate":
                migrate()
            case "run":
                run_jobs(arguments.config)
            case "plan":
                plan_work(arguments.config, arguments.workstream)
            case "register":
                register_name(arguments.kind, arguments.name)
    except (UnsafeServer, InvalidConfig, RunnerNameTaken, NotInLedger) as problem:
        sys.exit(str(problem))


def migrate() -> None:
    applied = set_up_ledger(
        read_address("FACTORY_ADMIN_URL"),
        LoginAddresses(
            owner=read_address("FACTORY_OWNER_URL"),
            runner=read_address("FACTORY_RUNNER_URL"),
            agent=read_address("FACTORY_AGENT_URL"),
        ),
    )
    print("Applied:", ", ".join(applied) if applied else "nothing, already up to date")


def run_jobs(config_path: Path) -> None:
    config = load_config(config_path)
    # Leaving through an exception stops the agent that is running.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("Stopped"))
    with ledger.connect(read_address("FACTORY_RUNNER_URL")) as connection:
        done = run_until_idle(connection, config)
    print(f"Jobs done: {done}")


def plan_work(config_path: Path, workstream: str) -> None:
    config = load_config(config_path)
    print("Tell the planner what you want. Press Ctrl-D to finish.")
    with (
        ledger.connect(read_address("FACTORY_RUNNER_URL")) as runner,
        ledger.connect(read_address("FACTORY_AGENT_URL")) as agent,
    ):
        hold_conversation(runner, agent, config, workstream, ask_owner, print)


def ask_owner() -> str | None:
    """Read one message, skipping empty ones. None means the owner is done."""
    try:
        while not (message := input("\n> ").strip()):
            continue
    except EOFError:
        return None
    return message


def register_name(kind: str, name: str) -> None:
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.register_entity(owner, kind, name)
    print(f'Added {kind} "{name}"')


def read_address(name: str) -> str:
    address = os.environ.get(name)
    if not address:
        sys.exit(f"{name} is not set. See .env.example.")
    return address


if __name__ == "__main__":
    main()
