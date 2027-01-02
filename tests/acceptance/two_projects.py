"""Gives the projects Factory and Garden work of their own, and starts planning."""

import os
import subprocess
import sys
from contextlib import nullcontext

import psycopg
from final_yes import write_story_script
from interruptions import run_to_the_end
from project import write_settings
from second_project import GARDEN_CODE, Garden, propose_for
from story_rows import approve_row

from factory import ledger

# The workstream of each project. The one of Garden has the name from the story.
WORKSTREAMS = {"Factory": "Main work", "Garden": "Garden"}


class TwoProjects:
    """The factory with a second project, and a way to start commands for each."""

    def __init__(self, factory, logins, admin_address) -> None:
        self.factory = factory
        self.logins = logins
        ledger.register_entity(factory.owner, "workstream", WORKSTREAMS["Factory"])
        self.garden = Garden(factory, logins, admin_address)
        with psycopg.connect(admin_address) as admin:
            admin.execute(
                "insert into factory.entity (kind, name, project_id) "
                "select 'workstream', %s, id from factory.entity "
                "where kind = 'project' and name = 'Garden'",
                [WORKSTREAMS["Garden"]],
            )
        self.garden.write_script(building=[GARDEN_CODE])

    def find(self, project):
        return self.garden if project == "Garden" else self.factory

    def command(self, project, *arguments, typed=""):
        """Run a command that is started for this project, with these typed lines."""
        place = self.find(project)
        settings = write_settings(place.folder / "factory.toml", place.config)
        command = [sys.executable, "-m", "factory.command", "--config", settings]
        logins = {
            "FACTORY_OWNER_URL": self.logins.owner,
            "FACTORY_RUNNER_URL": self.logins.runner,
            "FACTORY_AGENT_URL": self.logins.agent,
        }
        with self.garden.environment() if project == "Garden" else nullcontext():
            return subprocess.run(
                [*command, *arguments],
                env=os.environ | logins,
                input=typed,
                capture_output=True,
                text=True,
                check=False,
            )

    def plan(self, project):
        """Say one thing to the planner of this project, and return what it shows."""
        result = self.command(
            project, "plan", WORKSTREAMS[project], typed="What is next?\n"
        )
        assert result.returncode == 0, f"Planning failed: {result.stderr}"
        return result.stdout

    def add(self, project, kind, name, body):
        """Approve something right under this project, and return its id."""
        owner, person_id = self.factory.owner, self.factory.person_id
        project_id = ledger.find_entity(owner, "project", project)
        draft = ledger.Draft(kind, name, body, "Needed", part_of_id=project_id)
        number = ledger.propose_as_person(owner, person_id, draft)
        ledger.approve_proposal(owner, number, person_id)
        return ledger.find_entity(owner, kind, name)

    def build_row(self, **script):
        """Build a row of two stories in Factory, as far as its script lets it."""
        write_story_script(self.factory, **script)
        items = [
            propose_for(self.factory, "Factory", name) for name in ("First", "Second")
        ]
        approve_row(self.factory, self.logins, *items)
        run_to_the_end(self.factory, self.logins)
