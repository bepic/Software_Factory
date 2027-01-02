"""Gives a project a server for its repo, and starts the factory with its address.

The servers are folders on this computer, or answer like a web server does. The git that
the factory uses is the real one, so its words are real too. Nothing here repeats what
GitHub says beside them.
"""

import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import psycopg
from project import Factory, write_settings
from psycopg.rows import dict_row
from second_project import FILES, GARDEN_CODE, Garden, name_project

from factory import ledger
from factory.workspace import run_git

SETTING = "FACTORY_PROJECT_REPOSITORY"
WORKSTREAMS = {"Factory": "Main work", "Garden": "Garden"}
# Works whether the work folder is on a branch or not. GitHub doesn't care either.
MERGE = (
    "git -c user.name=Test -c user.email=test@localhost "
    'merge --quiet --no-ff --no-edit "$0" && git push --quiet origin HEAD:main'
)


class GardenWithAddress(Garden):
    """Garden, with an address that a test can change or take away."""

    project = "Garden"

    def __init__(self, first, logins, admin_address) -> None:
        super().__init__(first, logins, admin_address)
        self.prepare(admin_address)

    def prepare(self, admin_address):
        self.admin_address = admin_address
        self.address = str(self.server)
        self.change_command("merge", ["sh", "-c", MERGE, "{branch}"])
        self.write_script(building=[GARDEN_CODE])
        with psycopg.connect(admin_address) as admin:
            admin.execute(
                "insert into factory.entity (kind, name, project_id) "
                "select 'workstream', %s, id from factory.entity "
                "where kind = 'project' and name = %s",
                [WORKSTREAMS[self.project], self.project],
            )

    @contextmanager
    def environment(self):
        """Name the address in the environment, or leave it out if it is None."""
        with patch.dict(os.environ):
            os.environ.pop(SETTING, None)
            if self.address is not None:
                os.environ[SETTING] = self.address
            yield

    def add_examples(self, name):
        """Approve an effort of this project with one hidden example."""
        project_id = ledger.find_entity(self.owner, "project", self.project)
        draft = ledger.Draft(
            "epic", name, {"text": "Why"}, "Needed", part_of_id=project_id
        )
        number = ledger.propose_as_person(self.owner, self.person_id, draft)
        ledger.approve_proposal(self.owner, number, self.person_id)
        epic_id = ledger.find_entity(self.owner, "epic", name)
        ledger.add_example_outcome(self.owner, epic_id, self.person_id, "1 + 2 = 3")

    def command(self, *arguments, **variables):
        """Run a command of the owner, if needed with more in its environment."""
        settings = write_settings(self.folder / "factory.toml", self.config)
        logins = {
            "FACTORY_OWNER_URL": self.logins.owner,
            "FACTORY_RUNNER_URL": self.logins.runner,
            "FACTORY_AGENT_URL": self.logins.agent,
        }
        with self.environment():
            environment = os.environ | logins | variables
        return subprocess.run(
            [sys.executable, "-m", "factory.command", "--config", settings, *arguments],
            env=environment,
            input="What is next?\n",
            capture_output=True,
            text=True,
            check=False,
            # Without a terminal, so that git can't ask the developer for a login.
            start_new_session=True,
            umask=0o022,
        )

    def start_well(self, *arguments, **variables):
        arguments = arguments or ("run",)
        result = self.command(*arguments, **variables)
        assert result.returncode == 0, f"{arguments} failed: {result.stderr}"


class FactoryWithAddress(GardenWithAddress):
    """The project Factory, which also has a server and an address."""

    project = "Factory"

    def __init__(self, first, logins, admin_address) -> None:
        self.logins = logins
        self.status_page = first.config.status_page
        self.server = first.folder / "near.git"
        folder = first.folder / "near"
        folder.mkdir()
        Factory.__init__(self, folder, first.runner, first.owner, first.person_id)
        name_project(self.config, "Factory")
        self.prepare(admin_address)

    def commit(self, message, files):
        # Other files than Garden's. Otherwise both could have the same first commit.
        super().commit(message, files | {"README.md": "# Near\n"})


def create_server(place, files=FILES, branch="main"):
    """Create another repo with one commit, or with none if there are no files."""
    place.mkdir()
    run_git(place, "init", "--quiet", "--bare", f"--initial-branch={branch}")
    if files:
        publish(place, "Another start", files, start=None, branch=branch)
    return str(place)


def copy_server(server, place):
    """Copy a repo with its whole history, as a move or a fork does."""
    run_git(server, "clone", "--quiet", "--bare", str(server), str(place))
    return str(place)


@contextmanager
def open_clone(server):
    """Clone a repo to where the factory doesn't look."""
    with tempfile.TemporaryDirectory() as folder:
        run_git(Path(folder), "clone", "--quiet", str(server), "clone")
        yield Path(folder) / "clone"


def publish(server, message, files, start="origin/main", branch="main"):
    """Put a commit on top of this one, and make it the newest on the server.

    Without a start, it begins a new history.
    """
    with open_clone(server) as clone:
        begin = ["--orphan", "new"] if start is None else ["-B", "new", start]
        run_git(clone, "checkout", "--quiet", *begin)
        for path, text in files.items():
            (clone / path).parent.mkdir(parents=True, exist_ok=True)
            (clone / path).write_text(text)
        run_git(clone, "add", "--all")
        run_git(clone, "commit", "--quiet", "--message", message)
        run_git(clone, "push", "--quiet", "--force", "origin", f"HEAD:{branch}")


def read_main(server):
    """Return the files on the main branch of a server."""
    with open_clone(server) as clone:
        return read_files(clone)


def read_files(folder):
    """Return the files in a folder, without those of git."""
    return {
        name: content
        for name, content in read_everything(folder).items()
        if name.split("/")[0] != ".git" and content is not None
    }


def read_everything(folder):
    """Return all that is in a folder, with git's own files. Folders have no content."""
    return {
        path.relative_to(folder).as_posix(): (
            path.read_bytes() if path.is_file() else None
        )
        for path in [folder, *folder.rglob("*")]
        if path.exists()
    }


def read_remembered(admin_address):
    """Return the rows of the new table."""
    with psycopg.connect(admin_address, row_factory=dict_row) as admin:
        query = "select to_regclass('factory.project_repository') as name"
        assert admin.execute(query).fetchone()["name"], "No table project_repository"
        return admin.execute("select * from factory.project_repository").fetchall()


class Answers(BaseHTTPRequestHandler):
    """Answers each request with what the test gives: a code and a text."""

    def __init__(self, answer, *arguments) -> None:
        self.answer = answer
        super().__init__(*arguments)

    def do_GET(self):
        code, content = self.answer(self.path.partition("?")[0])
        self.send_response(code)
        if code == 401:
            # Without this, git doesn't see that a login is asked for.
            self.send_header("WWW-Authenticate", 'Basic realm="Test"')
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


@contextmanager
def serve(answer):
    """Start a web server on this computer, and give its address."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Answers, answer))
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
