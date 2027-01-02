"""Adds the project Garden, with a small repo of its own, and starts the factory for it.

The factory can't add a second project yet. So this adds one as the admin of the
database, as a later story will do in its own way. All tests that start the factory for
a second project use this file.
"""

import os
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

import psycopg
from interruptions import run_to_the_end
from project import ADD, Factory
from story_rows import describe, find_story, propose

from factory import ledger
from factory.workspace import run_git

GARDEN_CODE = {"write": {"src/calculator.py": ADD}}
FILES = {
    "src/calculator.py": "",
    "docs/garden.md": "# Garden\n",
    "tests/test_garden.py": "def test_garden():\n    assert True\n",
    "STANDARDS.md": "# Standards\n",
    "pyproject.toml": (
        '[project]\nname = "garden"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n'
    ),
    "uv.lock": (
        'version = 1\nrequires-python = ">=3.12"\n\n'
        '[[package]]\nname = "garden"\nversion = "0.1.0"\n'
        'source = { virtual = "." }\n'
    ),
    "ruff.toml": "",
    "pytest.ini": "[pytest]\npythonpath = src\naddopts = -p no:cacheprovider\n",
    ".gitignore": "__pycache__/\n.ruff_cache/\n",
    ".github/workflows/tests.yml": (
        "on: pull_request\n"
        "jobs:\n"
        "  tests:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - run: uv run pytest\n"
    ),
}
# Merges as GitHub does, and leaves the result on the server.
MERGE = (
    "git -c user.name=Test -c user.email=test@localhost "
    'merge --quiet --no-ff --no-edit "$0" && git push --quiet origin main'
)


class Garden(Factory):
    """The second project, in the same ledger and on the same page as the first."""

    def __init__(self, first: Factory, logins, admin_address) -> None:
        with psycopg.connect(admin_address) as admin:
            admin.execute(
                "insert into factory.entity (kind, name) values ('project', 'Garden')"
            )
        self.logins = logins
        self.status_page = first.config.status_page
        self.server = first.folder / "garden.git"
        folder = first.folder / "garden"
        folder.mkdir()
        super().__init__(folder, first.runner, first.owner, first.person_id)

    def _create_project(self) -> None:
        self.server.mkdir()
        run_git(self.server, "init", "--quiet", "--bare", "--initial-branch=main")
        run_git(self.folder, "clone", "--quiet", str(self.server), "project")
        run_git(self.repository, "checkout", "--quiet", "-B", "main")
        self.commit("Start", FILES)

    def _describe_config(self):
        config = super()._describe_config()
        commands = replace(
            config.commands,
            fetch=["git", "fetch", "--quiet", "origin", "main"],
            merge=["sh", "-c", MERGE, "{branch}"],
        )
        config = replace(
            config,
            base_ref="origin/main",
            status_page=self.status_page,
            commands=commands,
        )
        name_project(config, "Garden")
        return config

    def commit(self, message, files):
        """Write these files, and bring them to the main branch on the server."""
        for path, text in files.items():
            (self.repository / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repository / path).write_text(text)
        run_git(self.repository, "add", "--all")
        run_git(self.repository, "commit", "--quiet", "--message", message)
        run_git(self.repository, "push", "--quiet", "origin", "main")

    @contextmanager
    def environment(self):
        """Name Garden's repo in the environment, for a start inside this block."""
        address = {"FACTORY_PROJECT_REPOSITORY": str(self.server)}
        with patch.dict(os.environ, address):
            yield

    def start(self):
        """Start the factory for Garden, and let it do what is queued."""
        with self.environment():
            run_to_the_end(self, self.logins)


def name_project(config, name):
    """Add the line with the project to the settings."""
    # The settings are frozen so that the runner can't change them.
    object.__setattr__(config, "project", name)


def start_factory(factory, logins):
    """Start the factory with settings that have no line for the project."""
    vars(factory.config).pop("project", None)
    run_to_the_end(factory, logins)


def propose_for(factory, project, name, demoable=False):
    """Propose a story right under this project, and return its item."""
    project_id = ledger.find_entity(factory.owner, "project", project)
    return propose(factory, name, body=describe(demoable), part_of_id=project_id)


def add_story_to(factory, project, name, demoable=False):
    """Approve a story of this project, and return its id."""
    item = propose_for(factory, project, name, demoable)
    ledger.decide(factory.owner, item, factory.person_id, True)
    return find_story(factory, name)
