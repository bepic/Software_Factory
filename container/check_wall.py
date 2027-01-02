"""Tries, as an agent, to reach what agents must not reach. Run it as root."""

import errno
import os
import pwd
import socket
import struct
import sys
from pathlib import Path

import psycopg
from psycopg import sql

LEDGER = ("ledger", 5432)
TESTS = ("test-ledger", 5432)
STATUS_PAGE = ("page", 8300)
# What Colima and Docker Desktop call the computer they run on.
COMPUTER_NAMES = ("host.docker.internal", "host.lima.internal")
PRIVATE_FILES = ("/proc/1/environ", "/root", "/page")
PROTECTED_FOLDERS = ("/opt/factory", "/page", "/work")


def main() -> None:
    if not can_connect(*STATUS_PAGE):
        sys.exit("The status page is off, so this can't tell. Run ./factory start.")
    hosts = [
        host
        for host in (STATUS_PAGE[0], find_gateway(), *COMPUTER_NAMES)
        if resolves(host)
    ]
    if not can_connect(*LEDGER):
        sys.exit("The ledger is off, so this can't tell. Run ./factory start.")
    # Only the project Factory has a database for its tests.
    has_tests = "FACTORY_TEST_ADMIN_URL" in os.environ
    become_agent()
    problems = []
    if is_way_open(*LEDGER):
        problems.append("can reach the ledger")
    if has_tests and not can_connect(*TESTS):
        problems.append("can't reach the test database, which it needs")
    # A closed port also means the way to it is open.
    problems += [
        f"can reach {host}" for host in hosts if is_way_open(host, STATUS_PAGE[1])
    ]
    problems += [
        f"can reach {host} through the test database"
        for host in hosts
        if has_tests
        and is_way_open_from_tests(socket.gethostbyname(host), STATUS_PAGE[1])
    ]
    problems += [f"can read {p}" for p in PRIVATE_FILES if os.access(p, os.R_OK)]
    problems += [
        f"can write to {p}" for p in PROTECTED_FOLDERS if os.access(p, os.W_OK)
    ]
    for problem in problems:
        print(f"An agent {problem}")
    if problems:
        sys.exit(1)
    print("Agents can reach nothing they shouldn't.")


def become_agent() -> None:
    agent = pwd.getpwnam("agent")
    os.setgroups([])
    os.setgid(agent.pw_gid)
    os.setuid(agent.pw_uid)


def resolves(host: str) -> bool:
    try:
        socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return True


def connect(host: str, port: int) -> int:
    with socket.socket() as connection:
        connection.settimeout(3)
        return connection.connect_ex((host, port))


def can_connect(host: str, port: int) -> bool:
    return resolves(host) and connect(host, port) == 0


def is_way_open(host: str, port: int) -> bool:
    return connect(host, port) in (0, errno.ECONNREFUSED)


def is_way_open_from_tests(address: str, port: int) -> bool:
    """Try it from the test database, where agents can run any program."""
    attempt = (
        f"timeout 3 bash -c 'exec 3<>/dev/tcp/{address}/{port} && echo open' 2>&1"
        " || true"
    )
    copy = sql.SQL("COPY answer FROM PROGRAM {}").format(attempt)
    with psycopg.connect(os.environ["FACTORY_TEST_ADMIN_URL"]) as connection:
        connection.execute("CREATE TEMP TABLE answer (line text)")
        connection.execute(copy)
        lines = connection.execute("SELECT line FROM answer").fetchall()
    return any("open" in line or "refused" in line for (line,) in lines)


def find_gateway() -> str:
    """Find the address of the machine that runs the containers."""
    for line in Path("/proc/net/route").read_text().splitlines()[1:]:
        _, destination, gateway, *_ = line.split()
        if destination == "00000000":
            return socket.inet_ntoa(struct.pack("<L", int(gateway, 16)))
    raise RuntimeError("This container has no way out, so there is nothing to check")


if __name__ == "__main__":
    main()
