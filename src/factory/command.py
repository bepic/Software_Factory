"""The factory command."""

import argparse
import os
import signal
import sys
import webbrowser
from collections.abc import Callable
from functools import partial
from pathlib import Path

import psycopg

from factory import ledger
from factory.checks import fetch_base
from factory.claude_limit import describe_wait
from factory.config import Config, InvalidConfig, load_config
from factory.drift import flag_unusable_repository
from factory.examples import check_examples
from factory.ledger import NotInLedger
from factory.migrate import LoginAddresses, UnsafeServer, set_up_ledger
from factory.own_change import record_own_change
from factory.planning import hold_conversation
from factory.processes import PROJECT_REPOSITORY
from factory.project_repository import RepositoryRefused, fetch_project_repository
from factory.runner import RunnerNameTaken, run_until_idle, take_runner_name
from factory.size_answer import CHANGE_OPENING
from factory.status_page import show_time, write_status_page
from factory.step import CannotContinue
from factory.step_names import STEP_NAMES

# What a run exits with if the project's repo can't be used. Other errors give 1.
REPOSITORY_REFUSED = 3


def main() -> None:
    arguments = read_arguments()
    # Leaving through an exception stops the agent that is running.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("Stopped"))
    try:
        arguments.act(arguments)
    except (
        UnsafeServer,
        InvalidConfig,
        RunnerNameTaken,
        NotInLedger,
        CannotContinue,
    ) as problem:
        sys.exit(str(problem))
    except psycopg.errors.RaiseException as problem:
        # The ledger's own refusals are written to be read.
        sys.exit(problem.diag.message_primary)


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--config", type=Path, default=Path("factory.toml"))
    commands = parser.add_subparsers(required=True)

    def add(name: str, act: Callable[[argparse.Namespace], None], text: str):
        command = commands.add_parser(name, help=text)
        command.set_defaults(act=act)
        return command

    add("migrate", migrate, "create or update the ledger database")
    describe_name_commands(add)
    plan = add("plan", plan_work, "shape the next piece of work with the planner")
    plan.add_argument("workstream", help="what its cost counts towards")
    add("run", run_jobs, "do every queued job, then stop")
    add("check-work", check_work, "say whether a run would find work")
    add("status", show_status, "open the status page and mark it as seen")
    for name, text in (("approve", "approve"), ("decline", "decline")):
        command = add(name, decide, f"{text} an item on the status page")
        command.add_argument("item", help="such as p12, j7, e3 or r2")
        # The ledger refuses a no without a reason.
        command.add_argument("reason", nargs="?")
        command.set_defaults(approved=name == "approve")
    # The ledger refuses a row that is too short, in words that say why.
    add(
        "row", approve_row, "approve several stories, built in this order"
    ).add_argument("items", nargs="*", metavar="item", help="such as p12")
    change = add("change", request_change, "ask for a change to a large story")
    change.add_argument("item", help="a question about size, such as j7")
    change.add_argument("note", help="what the lead should change")
    show = add("show", show_example, "read a hidden example and its test")
    show.add_argument("item", help="such as e3")
    example = add("add-example", add_example, "add a hidden example to an epic")
    example.add_argument("epic")
    example.add_argument("outcome")
    check = add("check-examples", check_epic, "check an epic's hidden examples")
    check.add_argument("epic")
    return parser.parse_args()


def describe_name_commands(add: Callable[..., argparse.ArgumentParser]) -> None:
    """Describe the commands that need only the name of something."""
    register = add("register", register_name, "add a person or workstream")
    # The ledger refuses a project, in words that name the right command.
    register.add_argument("kind", choices=["person", "workstream", "project"])
    added = add("add-project", add_project, "add a project with its own repo")
    removed = add("remove-project", remove_project, "take back an unused project")
    forgotten = add("forget-repo", forget_repository, "let a project use another repo")
    for command in (register, added, removed, forgotten):
        command.add_argument("name")


def migrate(_arguments: argparse.Namespace) -> None:
    applied = set_up_ledger(
        read_address("FACTORY_ADMIN_URL"),
        LoginAddresses(
            owner=read_address("FACTORY_OWNER_URL"),
            runner=read_address("FACTORY_RUNNER_URL"),
            agent=read_address("FACTORY_AGENT_URL"),
        ),
    )
    print("Applied:", ", ".join(applied) if applied else "nothing, already up to date")


def register_name(arguments: argparse.Namespace) -> None:
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.register_entity(owner, arguments.kind, arguments.name)
    print(f'Added {arguments.kind} "{arguments.name}"')


def add_project(arguments: argparse.Namespace) -> None:
    name = arguments.name
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        # Tried and undone, so that the ledger's refusals come before the question.
        with owner.transaction(force_rollback=True):
            ledger.add_project(owner, name)
        if not confirm_repository(name, read_new_repository(name)):
            sys.exit("Nothing was added.")
        ledger.add_project(owner, name)
    print(f'Added project "{name}" and its workstream "{name}".')
    print(f'Check its repo with: ./factory --project "{name}" run')
    print(f'Then plan its work with: ./factory --project "{name}" plan "{name}"')


def read_new_repository(project: str) -> str:
    """Return the address of the repo for a new project, if it can be used."""
    address = os.environ.get(PROJECT_REPOSITORY)
    if not address:
        sys.exit(
            "The address is not set. "
            f'Add the project with: ./factory add-project "{project}"'
        )
    if "@" in address:
        # The address itself stays out of the words, because it may hold a token.
        sys.exit(
            "The address contains a login. Write it like https://github.com/name/repo."
        )
    return address


def confirm_repository(project: str, address: str) -> bool:
    print(f"Project: {project}\nRepo: {address}")
    try:
        return input("Is this the right repo? Type yes to add it: ") == "yes"
    except EOFError:
        return False


def remove_project(arguments: argparse.Namespace) -> None:
    name = arguments.name
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.remove_project(owner, name)
    print(f'Removed "{name}". Now delete its folder in ../software-factory-projects.')


def forget_repository(arguments: argparse.Namespace) -> None:
    name = arguments.name
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.forget_repository(owner, name)
    print(
        f'Forgot the repo of "{name}". '
        "The next start remembers the repo at its address."
    )


def run_jobs(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_RUNNER_URL")) as connection:
        # A mistyped project must stop the start before it changes anything.
        ledger.find_entity(connection, "project", config.project)
        # Before the change, because a start that is refused runs no story with it.
        take_runner_name(connection, config)
        try:
            is_fetched = fetch_project_repository(connection, config)
            # After the fetch, because the name of the change is looked up in that code.
            record_own_change(connection, config, arguments.config.resolve().parent)
            done = run_until_idle(connection, config, is_fetched)
        except RepositoryRefused as refusal:
            print(refusal, file=sys.stderr)
            flag_unusable_repository(connection, config.project, refusal.problems)
            write_status_page(connection, config.status_page)
            sys.exit(REPOSITORY_REFUSED)
    print(f"Jobs done: {done}")


def check_work(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        # Only looks, because taking the runner's name could stop a real start.
        if ledger.is_runner_on(owner):
            print("Already running.")
        elif wait := ledger.find_wait(owner):
            print(f"{describe_wait(wait)} until {show_time(wait['next_try_at'])}.")
        elif not (work := ledger.find_work(owner, config.runner_name)):
            print("No work.")
        elif work["is_ready"]:
            print(f"Work: {STEP_NAMES[work['stage']]} of {work['name']}")
        else:
            print(
                f'Not ready: the repo of "{work["project"]}" can\'t be used yet. '
                "The status page says why."
            )


def plan_work(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    print("Tell the planner what you want. Press Ctrl-D to finish.")
    with (
        ledger.connect(read_address("FACTORY_RUNNER_URL")) as runner,
        ledger.connect(read_address("FACTORY_AGENT_URL")) as agent,
    ):
        refuse_other_project(runner, config, "workstream", arguments.workstream)
        # Without an address, container/start.sh has already fetched the code.
        fetch = partial(fetch_project_repository, runner, config)
        fetch()
        hold_conversation(
            runner, agent, config, arguments.workstream, ask_owner, print, fetch
        )
        write_status_page(runner, config.status_page)


def show_status(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_RUNNER_URL")) as runner:
        write_status_page(runner, config.status_page)
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.mark_viewed(owner, ledger.find_only_person(owner))
    print(config.status_address)
    webbrowser.open(config.status_address)


def decide(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        ledger.decide(
            owner,
            arguments.item,
            ledger.find_only_person(owner),
            arguments.approved,
            arguments.reason,
        )
        write_status_page(owner, config.status_page)
    print("Approved" if arguments.approved else "Declined", arguments.item)


def approve_row(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        person_id = ledger.find_only_person(owner)
        names = ledger.approve_row(owner, arguments.items, person_id)
        write_status_page(owner, config.status_page)
    print(f"Approved {len(names)} stories. They are built in this order:")
    for position, name in enumerate(names, start=1):
        print(f"{position}. {name}")


def request_change(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    item, note = arguments.item, arguments.note
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        if not ledger.is_waiting_about_size(owner, item):
            sys.exit(
                "Only a waiting question about size takes a change. "
                f"Use approve or decline for {item}."
            )
        if not note.strip():
            sys.exit("Say what to change.")
        person_id = ledger.find_only_person(owner)
        ledger.decide(owner, item, person_id, True, CHANGE_OPENING + note)
        write_status_page(owner, config.status_page)
    print(f"Change requested for {item}. The lead makes it before the review.")


def add_example(arguments: argparse.Namespace) -> None:
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        epic_id = ledger.find_entity(owner, "epic", arguments.epic)
        person_id = ledger.find_only_person(owner)
        example_id = ledger.add_example_outcome(
            owner, epic_id, person_id, arguments.outcome
        )
    print(f"Added e{example_id}")


def show_example(arguments: argparse.Namespace) -> None:
    with ledger.connect(read_address("FACTORY_OWNER_URL")) as owner:
        example = ledger.find_example(owner, arguments.item)
    print(f"Example: {example['outcome']}\n")
    print(example["test"] or "It has no test yet.")
    if example["result"]:
        print(f"\nLast result on {example['checked_commit'][:10]}:")
        print(example["result"])


def check_epic(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    with ledger.connect(read_address("FACTORY_RUNNER_URL")) as runner:
        # Before the fetch, because that would already be in the wrong repo.
        refuse_other_project(runner, config, "epic", arguments.epic)
        take_runner_name(runner, config)
        if not fetch_project_repository(runner, config):
            fetch_base(config)
        check_examples(runner, config, arguments.epic, print)
        write_status_page(runner, config.status_page)


def refuse_other_project(
    connection: psycopg.Connection, config: Config, kind: str, name: str
) -> None:
    """Stop if this work isn't in the project, because an agent would read its repo."""
    # A mistyped project is refused in the same words as by a run.
    ledger.find_entity(connection, "project", config.project)
    project = ledger.find_project_of(connection, kind, name)
    if project != config.project:
        # The owner knows an epic as an effort.
        shown_kind = "effort" if kind == "epic" else kind
        raise CannotContinue(
            f'The {shown_kind} "{name}" belongs to the project "{project}", '
            f'but this start is for "{config.project}".'
        )


def ask_owner() -> str | None:
    """Read one message, skipping empty ones. None means the owner is done."""
    try:
        while not (message := input("\n> ").strip()):
            continue
    except EOFError:
        return None
    return message


def read_address(name: str) -> str:
    address = os.environ.get(name)
    if not address:
        sys.exit(f"{name} is not set. See .env.example.")
    return address


if __name__ == "__main__":
    main()
