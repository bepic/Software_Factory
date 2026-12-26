"""The factory command."""

import argparse
import os
import signal
import sys
from pathlib import Path

from factory import ledger
from factory.config import InvalidConfig, load_config
from factory.migrate import LoginAddresses, UnsafeServer, set_up_ledger
from factory.runner import RunnerNameTaken, run_until_idle


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the ledger database")
    run = commands.add_parser("run", help="do every queued job, then stop")
    run.add_argument("--config", type=Path, default=Path("factory.toml"))
    arguments = parser.parse_args()
    try:
        if arguments.command == "migrate":
            migrate()
        else:
            run_jobs(arguments.config)
    except (UnsafeServer, InvalidConfig, RunnerNameTaken) as problem:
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


def read_address(name: str) -> str:
    address = os.environ.get(name)
    if not address:
        sys.exit(f"{name} is not set. See .env.example.")
    return address


if __name__ == "__main__":
    main()
