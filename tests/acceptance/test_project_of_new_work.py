"""New work gets its project from where it hangs, and projects don't mix.

The factory can't add a second project yet. So these tests add one as the admin of the
database, as a later story will do in its own way.
"""

from contextlib import suppress
from dataclasses import dataclass

import psycopg
import pytest
from project import Factory, run_command
from story_rows import describe

from factory import ledger
from factory.ledger import Draft
from factory.planning import hold_conversation

SEVERAL_PROJECTS = (
    "The ledger has several projects. Name a parent, so that the project is clear."
)
NO_SECOND_PROJECT = (
    "A second project can't be added yet. The factory works only in the project "
    "Factory."
)
# The workstream of each project.
WORKSTREAMS = {"Factory": "Main work", "Other": "Other work"}


@dataclass(frozen=True)
class Projects:
    """A ledger with two projects, and a planner that was started for each."""

    factory: Factory
    agent: psycopg.Connection
    run_ids: dict[str, int]

    def find(self, kind, name):
        return ledger.find_entity(self.factory.owner, kind, name)

    def propose(self, author, kind, name, parent=None, sources=()):
        """Propose as a person, or as the planner of the project with this name."""
        draft = Draft(
            kind,
            name,
            describe() if kind == "story" else {"text": "Why"},
            "Needed",
            source_version_ids=sources,
            part_of_id=self.find(*parent) if parent else None,
        )
        if author == "person":
            owner, person_id = self.factory.owner, self.factory.person_id
            return ledger.propose_as_person(owner, person_id, draft)
        return ledger.propose(self.agent, self.run_ids[author], draft)

    def approve(self, proposal_id):
        """Return the id of the version that this creates."""
        owner, person_id = self.factory.owner, self.factory.person_id
        return ledger.approve_proposal(owner, proposal_id, person_id)

    def add(self, project, kind, name):
        """Add something to this project, and return the id of its version."""
        return self.approve(self.propose(project, kind, name))


def require_column(factory):
    rows = factory.read(
        "select table_name from information_schema.columns "
        "where table_schema = 'factory' and column_name = 'project_id'"
    )
    tables = {row["table_name"] for row in rows}
    assert tables >= {"entity", "proposal"}, "These tables have no project_id"


def add_second_project(admin_address):
    with psycopg.connect(admin_address) as admin:
        admin.execute(
            "insert into factory.entity (kind, name) values ('project', 'Other')"
        )
        admin.execute(
            "insert into factory.entity (kind, name, project_id) "
            "select 'workstream', %s, id from factory.entity "
            "where kind = 'project' and name = 'Other'",
            [WORKSTREAMS["Other"]],
        )


def start_two_projects(factory, agent, admin_address):
    require_column(factory)
    ledger.register_entity(factory.owner, "workstream", WORKSTREAMS["Factory"])
    add_second_project(admin_address)
    run_ids = {
        project: ledger.start_run(
            factory.runner,
            agent_id=ledger.find_entity(factory.owner, "agent", "planner"),
            subject_id=ledger.find_entity(factory.owner, "workstream", workstream),
            stage="planning",
            tool="claude",
            model="test-model",
            billing="subscription",
        )
        for project, workstream in WORKSTREAMS.items()
    }
    return Projects(factory, agent, run_ids)


@pytest.fixture
def start(factory, agent, test_ledger):
    """Each test starts the projects itself, because that checks the new column."""
    return lambda: start_two_projects(factory, agent, test_ledger.admin_address)


def read_project(factory, table, row_id):
    """Return the name of the project that a row belongs to, or None."""
    [row] = factory.read(
        f"select project.name from factory.{table} item "
        "left join factory.entity project on project.id = item.project_id "
        f"where item.id = {row_id}"
    )
    return row["name"]


def list_proposals(factory):
    return factory.read("select * from factory.proposal order by id")


def list_entities(factory):
    return factory.read("select * from factory.entity order by id")


def assert_refused(projects, message, *proposal, **details):
    """Expect exactly this refusal, and that nothing is stored."""
    before = list_proposals(projects.factory)
    with pytest.raises(psycopg.errors.RaiseException) as caught:
        projects.propose(*proposal, **details)
    assert caught.value.diag.message_primary == message
    assert list_proposals(projects.factory) == before


@pytest.mark.parametrize("project", WORKSTREAMS)
def test_planned_work_belongs_to_the_project_of_the_workstream(start, project):
    """The planner's work lands in the first project, or has none without a parent."""
    projects = start()
    parents = {"Orphan": None, "Child": ("workstream", WORKSTREAMS[project])}
    for name, parent in parents.items():
        proposal_id = projects.propose(project, "goal", name, parent)
        assert read_project(projects.factory, "proposal", proposal_id) == project


@pytest.mark.parametrize("project", WORKSTREAMS)
@pytest.mark.parametrize("kind", ["workstream", "project"])
def test_a_person_gives_the_project_with_the_parent(start, project, kind):
    """A person's work lands in the wrong project, or a project can't be a parent."""
    projects = start()
    parent = (kind, WORKSTREAMS[project] if kind == "workstream" else project)
    proposal_id = projects.propose("person", "goal", "New goal", parent)
    assert read_project(projects.factory, "proposal", proposal_id) == project


@pytest.mark.parametrize("project", WORKSTREAMS)
def test_a_change_by_a_person_stays_in_the_project_of_the_thing(start, project):
    """A change without a parent is refused, or moves to the first project."""
    projects = start()
    projects.add(project, "decision", "Language")
    proposal_id = projects.propose("person", "decision", "Language")
    assert read_project(projects.factory, "proposal", proposal_id) == project


def test_with_one_project_a_person_needs_no_parent(factory):
    """A person must name a parent although only one project is possible."""
    require_column(factory)
    draft = Draft("story", "Alone", describe(), "Needed")
    number = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    assert read_project(factory, "proposal", number) == "Factory"


def test_with_several_projects_a_person_must_give_a_hint(start):
    """The factory guesses the project, and work lands in the wrong one."""
    projects = start()
    assert_refused(projects, SEVERAL_PROJECTS, "person", "goal", "New goal")


@pytest.mark.parametrize(
    ("kind", "name"),
    [("goal", "Far goal"), ("workstream", "Other work"), ("project", "Other")],
)
def test_a_parent_from_another_project_is_refused(start, kind, name):
    """The planner moves its work to another project by naming a parent there."""
    projects = start()
    projects.add("Other", "goal", "Far goal")
    message = (
        f'The {kind} "{name}" belongs to another project. '
        "Choose a parent in this project."
    )
    assert_refused(projects, message, "Factory", "epic", "Near", (kind, name))


@pytest.mark.parametrize("author", ["Factory", "person"])
@pytest.mark.parametrize("kind", ["decision", "story"])
def test_a_source_from_another_project_is_refused(start, author, kind):
    """Work builds on another project, or only the planner is stopped."""
    projects = start()
    near = projects.add("Factory", "decision", "Near source")
    far = projects.add("Other", kind, "Far source")
    message = (
        f'The {kind} "Far source" belongs to another project. '
        "Build only on this project's work."
    )
    proposal = (author, "goal", "New goal", ("workstream", "Main work"))
    assert_refused(projects, message, *proposal, sources=[near, far])
    # A source of the same project is the way out.
    proposal_id = projects.propose(*proposal, sources=[near])
    assert read_project(projects.factory, "proposal", proposal_id) == "Factory"


@pytest.mark.parametrize("author", ["Factory", "person"])
@pytest.mark.parametrize("kind", ["story", "decision"])
def test_a_name_that_another_project_uses_is_refused(start, author, kind):
    """A proposal with a used name replaces the work of another project."""
    projects = start()
    projects.add("Other", kind, "Used")
    parent = ("workstream", "Main work")
    message = f'Another project already has a {kind} named "Used". Choose another name.'
    assert_refused(projects, message, author, kind, "Used", parent)
    # The name is only taken for the same kind.
    proposal_id = projects.propose(author, "goal", "Used", parent)
    assert read_project(projects.factory, "proposal", proposal_id) == "Factory"


def test_an_approved_item_keeps_the_project_of_its_proposal(start, test_ledger):
    """An item gets no project or the wrong one, or can move to another later."""
    projects = start()
    projects.add("Other", "story", "Far story")
    story_id = projects.find("story", "Far story")
    assert read_project(projects.factory, "entity", story_id) == "Other"

    projects.approve(projects.propose("person", "story", "Far story"))
    versions = projects.factory.read(
        f"select number from factory.entity_version where entity_id = {story_id}"
    )
    assert len(versions) == 2
    assert read_project(projects.factory, "entity", story_id) == "Other"

    # Not even the admin of the database can change it by accident.
    with (
        suppress(psycopg.Error),
        psycopg.connect(test_ledger.admin_address) as admin,
    ):
        admin.execute(
            "update factory.entity set project_id = %s where id = %s",
            [projects.find("project", "Factory"), story_id],
        )
    assert read_project(projects.factory, "entity", story_id) == "Other"


def test_the_planner_gets_the_reason_with_its_next_turn(start):
    """The planner isn't told why, or the refused proposal still waits for a yes."""
    projects = start()
    factory = projects.factory
    projects.add("Other", "goal", "Far goal")
    before = list_proposals(factory)
    effort = {
        "kind": "epic",
        "name": "Near effort",
        "reason": "Asked for",
        "body": {"text": "Why"},
        "part_of": {"kind": "goal", "name": "Far goal"},
        "built_on": [],
    }
    answers = [
        {"say": "Here", "proposals": proposals, "session": "session-1"}
        for proposals in ([effort], [])
    ]
    factory.write_script(planning=[{"say": [{"answer": one}]} for one in answers])
    messages = iter(["Plan it", "Again"])
    hold_conversation(
        factory.runner,
        projects.agent,
        factory.config,
        WORKSTREAMS["Factory"],
        lambda: next(messages, None),
        lambda _: None,
    )

    [result] = factory.list_tasks("planning")[1]["task"]["proposal_results"]
    assert (
        'The goal "Far goal" belongs to another project. '
        "Choose a parent in this project."
    ) in result
    assert list_proposals(factory) == before


def test_a_second_project_cannot_be_registered(factory, logins):
    """The factory takes a second project, and builds its work in the wrong repo."""
    before = list_entities(factory)
    result = run_command(factory, logins, "register", "project", "Second")
    assert result.returncode != 0, "The project was added"
    assert result.stderr.strip() == NO_SECOND_PROJECT
    assert list_entities(factory) == before


def test_a_new_workstream_belongs_to_factory(factory, logins):
    """A new workstream has no project, or a new person gets one."""
    require_column(factory)
    result = run_command(factory, logins, "register", "workstream", "New work")
    assert result.returncode == 0, result.stderr
    assert result.stdout == 'Added workstream "New work"\n'
    workstream_id = ledger.find_entity(factory.owner, "workstream", "New work")
    assert read_project(factory, "entity", workstream_id) == "Factory"
    assert read_project(factory, "entity", factory.person_id) is None


def test_with_several_projects_a_workstream_is_refused(start, logins):
    """The factory guesses the project of a new workstream."""
    factory = start().factory
    before = list_entities(factory)
    result = run_command(factory, logins, "register", "workstream", "New work")
    assert result.returncode != 0, "The workstream was added"
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
    assert list_entities(factory) == before
