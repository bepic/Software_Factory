"""Proposes stories, approves them as a row, and says what the factory does next."""

from project import run_command
from shown_page import ShownPage
from test_step_line import load_source
from test_story_path import finish_job, move_to

from factory import ledger
from factory.ledger import Draft

RUNNER_IS_OFF = "The runner is off."


def describe(demoable=True):
    return {"criteria": ["Adds"], "demoable": demoable, "before": "No", "after": "Yes"}


def propose(factory, name, kind="story", body=None, part_of_id=None):
    """Propose something, and return its item, such as p12."""
    draft = Draft(kind, name, body or describe(), "Needed", part_of_id=part_of_id)
    number = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    return f"p{number}"


def approve_row(factory, logins, *items):
    """Approve these proposals with the owner's command, and return what it prints."""
    result = run_command(factory, logins, "row", *items)
    assert result.returncode == 0, f"The row was not approved: {result.stderr}"
    return result.stdout


def start_row(factory, logins, *names, demoable=True):
    items = [propose(factory, name, body=describe(demoable)) for name in names]
    return approve_row(factory, logins, *items)


def find_story(factory, name):
    return ledger.find_entity(factory.owner, "story", name)


def claim_next(factory):
    """Start the next step as the factory does. Returns its story and stage."""
    job_id = ledger.claim_job(factory.runner, factory.config.runner_name)
    if job_id is None:
        return None
    [job] = factory.read(
        "select story.name, job.stage from factory.job "
        f"join factory.entity story on story.id = job.story_id where job.id = {job_id}"
    )
    return job["name"], job["stage"]


def finish_story(factory):
    """Take the story whose turn it is through all seven steps."""
    move_to(factory, "architecture_record")
    finish_job(factory, "passed")


def flag_mismatch(factory, name):
    mismatch = {"story_id": find_story(factory, name), "detail": "It has moved"}
    ledger.record_drift(factory.runner, [mismatch])


def hold(factory, name, how):
    """Stop the story whose next step is queued, in one of the ways it can stop."""
    if how == "mismatch":
        flag_mismatch(factory, name)
    else:
        finish_job(factory, how, stage_if_approved="building")


def find_heading(page, name):
    """Return the heading of a story's entry on the status page."""
    [heading] = [
        element
        for element in page.elements
        if element.tag == "h3" and element.read_text().startswith(f"Story {name} ·")
    ]
    return heading


def read_heading(factory, name):
    return find_heading(ShownPage(load_source(factory)), name).read_text()


def read_entry(factory, name):
    page = ShownPage(load_source(factory))
    return page.read_shown(within=page.parents[find_heading(page, name)])


def read_home(factory):
    return ShownPage(load_source(factory)).read_shown()
