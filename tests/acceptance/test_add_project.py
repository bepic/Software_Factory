"""`factory add-project` adds a project with its workstream, after the owner's yes."""

import psycopg
import pytest
from added_projects import (
    ADDRESS,
    add_project,
    add_well,
    assert_refused,
    read_sorted_ledger,
    remember,
)

from factory import ledger

QUESTION = (
    f"Project: Garden\nRepo: {ADDRESS}\nIs this the right repo? Type yes to add it:"
)
ADDED = (
    'Added project "Garden" and its workstream "Garden".\n'
    'Check its repo with: ./factory --project "Garden" run\n'
    'Then plan its work with: ./factory --project "Garden" plan "Garden"'
)
NOT_REMEMBERED = (
    "The factory doesn't remember its own repo yet. Run ./factory run once, then add "
    "the project."
)
NO_FOLDER = (
    "A project's name can't contain / or a line break, or start with a dot, because a "
    "folder gets this name. Choose another name."
)
PROJECT_EXISTS = 'There is already a project named "Garden".'
WORKSTREAM_EXISTS = (
    'There is already a workstream named "Garden". Choose another name for the project.'
)
NO_ADDRESS = (
    'The address is not set. Add the project with: ./factory add-project "Garden"'
)
HAS_LOGIN = "The address contains a login. Write it like https://github.com/name/repo."
WITH_TOKEN = "https://made-up-token@github.com/example/garden"
WITH_PASSWORD = "https://someone:made-up-password@github.com/example/garden"


def list_entities(factory):
    return factory.read(
        "select item.kind, item.name, project.name as project "
        "from factory.entity item "
        "left join factory.entity project on project.id = item.project_id "
        "order by item.id"
    )


def test_a_yes_adds_the_project_and_its_workstream(factory, logins):
    """The owner can't see what they agree to, or the workstream is in Factory."""
    remember(factory)
    before = list_entities(factory)

    result = add_project(factory, logins, "Garden")

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(QUESTION)
    assert result.stdout.removeprefix(QUESTION).strip() == ADDED
    assert list_entities(factory) == [
        *before,
        {"kind": "project", "name": "Garden", "project": None},
        {"kind": "workstream", "name": "Garden", "project": "Garden"},
    ]


@pytest.mark.parametrize(
    "typed",
    ["no\n", "y\n", "Yes\n", "yes please\n", "\n", ""],
    ids=["no", "y", "capital", "more words", "empty line", "no answer"],
)
def test_any_other_answer_adds_nothing(factory, logins, test_ledger, typed):
    """A slip of the keyboard, or nobody at the keyboard, adds a project."""
    remember(factory)
    before = read_sorted_ledger(test_ledger.admin_address)

    result = add_project(factory, logins, "Garden", typed=typed)

    assert result.returncode != 0
    assert result.stdout.startswith(QUESTION), result.stderr
    said = result.stdout.removeprefix(QUESTION) + result.stderr
    assert said.strip() == "Nothing was added."
    assert read_sorted_ledger(test_ledger.admin_address) == before


def test_a_failure_halfway_adds_nothing(factory, logins, test_ledger):
    """A project without a workstream stays behind, and its name is taken."""
    remember(factory)
    before = list_entities(factory)
    with psycopg.connect(test_ledger.admin_address, autocommit=True) as admin:
        admin.execute(
            "create function public.fail() returns trigger language plpgsql as "
            "$$ begin raise exception 'Stopped by the test'; end $$"
        )
        admin.execute(
            "create trigger fail before insert on factory.entity for each row "
            "when (new.kind = 'workstream') execute function public.fail()"
        )
        assert add_project(factory, logins, "Garden").returncode != 0
        assert list_entities(factory) == before
        admin.execute("drop trigger fail on factory.entity")

    add_well(factory, logins, "Garden")


def remember_only_another_repo(factory, _logins, _name, admin_address):
    with psycopg.connect(admin_address) as admin:
        admin.execute(
            "insert into factory.entity (kind, name) values ('project', 'Other')"
        )
    remember(factory, "Other")


def use_name_for_workstream(factory, _logins, name, _admin_address):
    remember(factory)
    ledger.register_entity(factory.owner, "workstream", name)


def use_name_for_project(factory, logins, name, _admin_address):
    remember(factory)
    add_well(factory, logins, name)


@pytest.mark.parametrize(
    "address", [None, WITH_TOKEN], ids=["no address", "with a login"]
)
@pytest.mark.parametrize(
    ("prepare", "name", "words"),
    [
        (remember_only_another_repo, ".Garden", NOT_REMEMBERED),
        (use_name_for_workstream, "Gar/den", NO_FOLDER),
        (use_name_for_workstream, "Gar\nden", NO_FOLDER),
        (use_name_for_workstream, ".Garden", NO_FOLDER),
        (use_name_for_project, "Garden", PROJECT_EXISTS),
        (use_name_for_workstream, "Garden", WORKSTREAM_EXISTS),
    ],
    ids=["not remembered", "slash", "line break", "dot", "project", "workstream"],
)
def test_the_first_problem_is_told_before_the_question(
    factory, logins, test_ledger, prepare, name, words, address
):
    """A problem is missed, told after a later one, or told with the login."""
    # Each case also has problems that come later in the order.
    prepare(factory, logins, name, test_ledger.admin_address)
    before = read_sorted_ledger(test_ledger.admin_address)

    assert_refused(add_project(factory, logins, name, address), words)

    assert read_sorted_ledger(test_ledger.admin_address) == before


@pytest.mark.parametrize(
    ("address", "words"),
    [
        (None, NO_ADDRESS),
        ("", NO_ADDRESS),
        (WITH_TOKEN, HAS_LOGIN),
        (WITH_PASSWORD, HAS_LOGIN),
    ],
    ids=["not set", "empty", "token", "name and password"],
)
def test_an_address_that_cannot_be_used_is_refused(
    factory, logins, test_ledger, address, words
):
    """A project is added without an address, or a token is shown on the screen."""
    remember(factory)
    before = read_sorted_ledger(test_ledger.admin_address)

    assert_refused(add_project(factory, logins, "Garden", address), words)

    assert read_sorted_ledger(test_ledger.admin_address) == before


def test_the_ledger_itself_waits_for_the_repo_of_factory(factory):
    """Another way to the ledger adds a project that can claim Factory's repo."""
    operations = factory.read(
        "select proname from pg_proc where pronamespace = 'factory'::regnamespace"
    )
    assert {"proname": "add_project"} in operations, "There is no add_project"
    before = list_entities(factory)
    add = "select factory.add_project(%s)"

    with pytest.raises(psycopg.errors.RaiseException):
        factory.owner.execute(add, ["Garden"])
    assert list_entities(factory) == before

    remember(factory)
    factory.owner.execute(add, ["Garden"])
    assert len(list_entities(factory)) == len(before) + 2
