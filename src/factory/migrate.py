"""Creates the ledger's tables, functions and logins."""

from dataclasses import dataclass
from importlib.resources import files

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


class UnsafeServer(Exception):
    """The database server would let an agent sign in as the owner."""


@dataclass(frozen=True)
class LoginAddresses:
    """The connection address each kind of user signs in with."""

    owner: str
    runner: str
    agent: str

    def by_role(self) -> dict[str, str]:
        return {
            "factory_owner": self.owner,
            "factory_runner": self.runner,
            "factory_agent": self.agent,
        }


def set_up_ledger(admin_address: str, logins: LoginAddresses) -> list[str]:
    """Bring the database up to date and return the migrations applied."""
    refuse_shared_logins(logins)
    with psycopg.connect(admin_address) as connection:
        create_shared_roles(connection, list(logins.by_role()))
        applied = apply_migrations(connection)
        for role, address in logins.by_role().items():
            create_login(connection, role, address)
    refuse_ignored_passwords(logins)
    return applied


def refuse_shared_logins(logins: LoginAddresses) -> None:
    users = [conninfo_to_dict(address)["user"] for address in logins.by_role().values()]
    if len(set(users)) != len(users):
        raise ValueError("The owner, runner and agent each need their own login.")


def create_shared_roles(connection: psycopg.Connection, roles: list[str]) -> None:
    """Create the roles that every ledger on this server shares."""
    for role in roles:
        try:
            with connection.transaction():
                connection.execute(
                    sql.SQL("create role {} nologin").format(sql.Identifier(role))
                )
        except (psycopg.errors.DuplicateObject, psycopg.errors.UniqueViolation):
            # It exists, or another ledger's setup created it at the same moment.
            continue


def apply_migrations(connection: psycopg.Connection) -> list[str]:
    # Two setups at once would both see the same migrations as missing.
    connection.execute("select pg_advisory_xact_lock(hashtext('factory migrations'))")
    connection.execute(
        "create table if not exists public.factory_migration "
        "(name text primary key, applied_at timestamptz not null default now())"
    )
    rows = connection.execute("select name from public.factory_migration").fetchall()
    done = {name for (name,) in rows}
    migrations = files("factory").joinpath("migrations").iterdir()
    pending = sorted(
        (path for path in migrations if path.name.endswith(".sql")),
        key=lambda path: path.name,
    )
    applied = []
    for path in pending:
        if path.name in done:
            continue
        connection.execute(path.read_text())
        connection.execute(
            "insert into public.factory_migration (name) values (%s)", [path.name]
        )
        applied.append(path.name)
    return applied


def create_login(connection: psycopg.Connection, role: str, address: str) -> None:
    settings = conninfo_to_dict(address)
    login = sql.Identifier(settings["user"])
    exists = connection.execute(
        "select 1 from pg_roles where rolname = %s", [settings["user"]]
    ).fetchone()
    if not exists:
        connection.execute(sql.SQL("create role {} login").format(login))
    connection.execute(
        sql.SQL("alter role {} password {}").format(
            login, sql.Literal(settings["password"])
        )
    )
    connection.execute(sql.SQL("grant {} to {}").format(sql.Identifier(role), login))


def refuse_ignored_passwords(logins: LoginAddresses) -> None:
    # Homebrew and Postgres.app accept any password from this machine by default.
    # An agent could then sign in as the owner and approve its own work.
    # Signing in properly first shows that a refusal is about the password.
    psycopg.connect(logins.owner).close()
    wrong_password = make_conninfo(logins.owner, password="deliberately-wrong")
    try:
        psycopg.connect(wrong_password).close()
    except psycopg.OperationalError:
        return
    raise UnsafeServer(
        "This Postgres server accepts any password, so an agent could approve its "
        "own work. Use the server in compose.yaml, or set scram-sha-256 in "
        "pg_hba.conf."
    )
