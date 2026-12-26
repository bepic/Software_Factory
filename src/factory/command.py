"""The factory command."""

import argparse
import os
import sys

from factory.migrate import LoginAddresses, UnsafeServer, set_up_ledger


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the ledger database")
    parser.parse_args()
    try:
        applied = set_up_ledger(
            os.environ["FACTORY_ADMIN_URL"],
            LoginAddresses(
                owner=os.environ["FACTORY_OWNER_URL"],
                runner=os.environ["FACTORY_RUNNER_URL"],
                agent=os.environ["FACTORY_AGENT_URL"],
            ),
        )
    except KeyError as missing:
        sys.exit(f"{missing.args[0]} is not set. See .env.example.")
    except UnsafeServer as problem:
        sys.exit(str(problem))
    print("Applied:", ", ".join(applied) if applied else "nothing, already up to date")
