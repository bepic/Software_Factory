"""Fills a ledger from before the update to projects, and reads all that it holds.

It calls the database functions of that time directly. The Python operations follow
the newest ledger, so a later story could change what they send.
"""

import shutil
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.resources import files

from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from factory.migrate import set_up_ledger

BEFORE_PROJECTS = "0011_not_yet.sql"
PROJECT_UPDATE = "0012_project.sql"
STORY = {"criteria": ["Adds"], "demoable": False, "before": "No", "after": "Yes"}
TEXT = {"text": "Why"}


def update_to(last, test_ledger, folder, monkeypatch, added_sql=""):
    """Apply the updates up to this one, with SQL added to it. Returns their names."""
    migrations = folder / f"up to {last}{' changed' if added_sql else ''}/migrations"
    migrations.mkdir(parents=True)
    for path in files("factory").joinpath("migrations").iterdir():
        if path.name.endswith(".sql") and path.name <= last:
            shutil.copy(str(path), migrations)
    if added_sql:
        with (migrations / last).open("a") as file:
            file.write(f"\n{added_sql}\n")
    with monkeypatch.context() as patch:
        patch.setattr("factory.migrate.files", lambda _package: migrations.parent)
        return set_up_ledger(test_ledger.admin_address, test_ledger.logins)


class OldLedger:
    """The operations of a ledger that was last updated with 0011_not_yet.sql."""

    def __init__(self, connection) -> None:
        self.connection = connection
        self.person_id = self.call("register_entity", "person", "Test owner")

    def call(self, function, *arguments):
        query = sql.SQL("select factory.{}({})").format(
            sql.Identifier(function),
            sql.SQL(", ").join([sql.Placeholder()] * len(arguments)),
        )
        return self.connection.execute(query, arguments).fetchone()[0]

    def read_value(self, query, *arguments):
        return self.connection.execute(query, arguments).fetchone()[0]

    def propose(self, kind, name, parent=None, sources=(), body=None):
        body = Jsonb(body or (STORY if kind == "story" else TEXT))
        given = (kind, name, body, "Needed", list(sources), parent)
        return self.call("propose_as_person", self.person_id, *given)

    def add(self, kind, name, parent=None, sources=(), body=None):
        """Propose and approve something. Returns the id of its version."""
        proposal_id = self.propose(kind, name, parent, sources, body)
        return self.call("approve_proposal", proposal_id, self.person_id)

    def find(self, kind, name):
        query = "select id from factory.entity where kind = %s and name = %s"
        return self.read_value(query, kind, name)

    def start_run(self, agent, subject_id, stage, job_id=None, billing="subscription"):
        agent_id = self.find("agent", agent)
        given = (agent_id, subject_id, stage, job_id, "claude", "test-model", billing)
        return self.call("start_run", *given)

    def claim(self):
        """Claim the next step, and return it with its story."""
        job_id = self.call("claim_job", "old runner", None)
        query = "select story_id from factory.job where id = %s"
        return job_id, self.read_value(query, job_id)

    def finish(self, job_id, result, evidence=None, next_stage=None, if_approved=None):
        fix_round = 0 if next_stage else None
        given = (job_id, None, result, "Because", Jsonb(evidence or {}), "It works")
        then = ("abc123", next_stage, fix_round, if_approved, None)
        return self.call("record_result", *given, *then)

    def merge_next(self, main_version):
        """Take the story whose turn it is into main."""
        job_id, _ = self.claim()
        self.finish(job_id, "passed", next_stage="merging")
        job_id, _ = self.claim()
        self.finish(job_id, "passed", {"main_version": main_version})

    def answer_newest_card(self, approved, note):
        number = self.read_value("select max(id) from factory.final_question")
        self.call("decide", f"r{number}", self.person_id, approved, note)


def fill(old):
    """Put work of every kind and in every state into the ledger."""
    _add_plans(old)
    _add_rows(old)
    _add_stopped_stories(old)
    _add_proposals(old)
    _add_what_runs_leave(old)


def _add_plans(old):
    workstream_id = old.call("register_entity", "workstream", "Main work")
    old.add("goal", "Old goal", workstream_id)
    old.add("goal", "Goal without a parent")
    old.add("epic", "Old effort", old.find("goal", "Old goal"))
    old.add("rule", "Old rule")
    first = old.add("decision", "Language", body={"text": "Python"})
    old.add("decision", "Language", body={"text": "Go"})
    old.first_language = first


def _add_rows(old):
    """Merge two rows. One has the final yes, and the other a "not yet"."""
    effort_id = old.find("epic", "Old effort")
    for row, approved in ((1, True), (2, False)):
        items = [
            old.propose("story", f"Row {row} with a parent", effort_id),
            old.propose("story", f"Row {row} without a parent"),
        ]
        old.call("approve_row", [f"p{item}" for item in items], old.person_id)
        for number in range(2):
            old.merge_next(f"main {row}.{number}")
        old.answer_newest_card(approved, None if approved else "Too slow")


def _add_stopped_stories(old):
    effort_id = old.find("epic", "Old effort")
    old.add("story", "Blocked", effort_id)
    job_id, _ = old.claim()
    old.finish(job_id, "blocked", if_approved="building")
    for name in ("Ended", "Waiting for you"):
        old.add("story", name)
        job_id, _ = old.claim()
        old.finish(job_id, "waiting_on_owner", if_approved="building")
        if name == "Ended":
            old.call("answer_job", job_id, old.person_id, False, "No")
    old.add("story", "On the first version", effort_id, [old.first_language])


def _add_proposals(old):
    old.propose("story", "Waiting proposal", old.find("epic", "Old effort"))
    old.propose("decision", "Language", body={"text": "Rust"})
    rejected = old.propose("goal", "Rejected proposal")
    old.call("reject_proposal", rejected, old.person_id, "No")


def _add_what_runs_leave(old):
    """Add runs with both kinds of cost, and everything that hangs on a run."""
    workstream_id = old.find("workstream", "Main work")
    run_id = old.start_run("planner", workstream_id, "planning", None, "token_billed")
    agents_proposal = ("goal", "Planned goal", Jsonb(TEXT), "Asked for", [], None)
    old.call("propose", run_id, *agents_proposal)
    cost = (Decimal("0.5"), Decimal("0.25"), None)
    old.call("record_usage", run_id, 1, 2, 3, 4, *cost)
    old.call("finish_run", run_id, "succeeded", None)

    job_id, story_id = old.claim()
    run_id = old.start_run("architect", story_id, "architecture_check", job_id)
    old.call("record_usage", run_id, 5, 6, 7, 8, Decimal("1.5"), None, "five_hour")
    old.call("write_note", run_id, story_id, "Read this first")
    old.call("record_tool_call", run_id, "Read", "ledger.py", 10, False)
    resets_at = datetime.now(UTC) + timedelta(hours=1)
    old.call("record_allowance", run_id, 0.5, resets_at, 0.25, resets_at)
    effort_id = old.find("epic", "Old effort")
    example_id = old.call("add_example_outcome", effort_id, old.person_id, "2 + 2 = 4")
    old.call("store_example_test", example_id, run_id, "assert 2 + 2 == 4")
    limit = ("Limit reached", "five_hour", resets_at.timestamp())
    old.call("wait_for_limit", run_id, *limit)

    old.call("mark_viewed", old.person_id)
    old.call("record_factory_change", "fingerprint", "abc123", "A change")
    flags = [
        {"story_id": story_id, "detail": "The branch has moved"},
        {"story_id": None, "detail": "A branch belongs to no story"},
    ]
    old.call("record_drift", Jsonb(flags))


def list_columns(connection):
    """Return the columns of each table, by the name of the table."""
    return _list_columns(connection, "BASE TABLE")


def _list_columns(connection, table_type):
    rows = connection.execute(
        "select table_name, array_agg(column_name::text order by ordinal_position) "
        "from information_schema.columns "
        "join information_schema.tables using (table_schema, table_name) "
        "where table_schema = 'factory' and table_type = %s group by table_name",
        [table_type],
    )
    return dict(rows.fetchall())


def read_columns(connection, columns):
    """Return every row of these tables, with only these columns."""
    return {
        table: sorted(read_rows(connection, table, names), key=repr)
        for table, names in columns.items()
    }


def read_rows(connection, table, columns):
    query = sql.SQL("select {} from factory.{}").format(
        sql.SQL(", ").join(map(sql.Identifier, columns)), sql.Identifier(table)
    )
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query).fetchall()


def read_derived(connection):
    """Return what the page and the agents get: the views, and each step's task."""
    views = read_columns(connection, _list_columns(connection, "VIEW"))
    tasks = connection.execute(
        "select id, factory.job_context(id) from factory.job order by id"
    )
    return views | {"tasks": tasks.fetchall()}


def read_functions(connection):
    """Return the source of every operation and every trigger."""
    return connection.execute(
        "select pg_get_functiondef(oid) from pg_proc "
        "where pronamespace = 'factory'::regnamespace "
        "union all select pg_get_triggerdef(oid) from pg_trigger "
        "where not tgisinternal order by 1"
    ).fetchall()
