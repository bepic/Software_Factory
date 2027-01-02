"""Reads what the page says under "Blocked" about a repo that can't be used.

No browser runs here. shown_page.py works out what is shown.
"""

import re
from datetime import timedelta
from typing import NamedTuple

import psycopg
from project_repositories import open_clone
from shown_page import ShownPage
from test_story_explains_itself import TIME

from factory.workspace import run_git

START_AGAIN = "When this is solved, start it with: factory run"
NEXT_TRY = "The next try is after "
ENTRY = re.compile(
    rf"Repo · can't be used yet, found ({TIME}) "
    rf"(.+?) ({NEXT_TRY}{TIME}\.|{re.escape(START_AGAIN)})(?= |$)"
)
OPENING = 'The repo of "'


class Entry(NamedTuple):
    found: str
    words: str
    last_line: str


def read_page(place):
    """Return the text of the page as the last command left it."""
    page = place.config.status_page
    assert page.exists(), "No page was written"
    return ShownPage(page.read_text()).read_shown()


def read_blocked(place):
    after = read_page(place).split("What is stuck or doesn't match git, and why.")[1]
    return after.split("What the factory is working on now")[0].strip()


def list_entries(place):
    """List what the page says about repos that can't be used, sorted by words."""
    found = [Entry(*groups) for groups in ENTRY.findall(read_blocked(place))]
    return sorted(found, key=lambda entry: entry.words)


def split_words(printed):
    """Return each printed problem, sorted. The story leaves their order open."""
    parts = " ".join(printed.split()).split(OPENING)
    assert parts[0] == "", f"Something else was printed first: {printed}"
    return sorted(OPENING + part.strip() for part in parts[1:])


def read_flags(place):
    """Return the open and solved flags of the started project, and those of others."""
    flags = place.read(
        "select flag.*, project.name as project from factory.drift_flag flag "
        "join factory.entity project on project.id = flag.project_id order by flag.id"
    )
    own = [flag for flag in flags if flag["project"] == place.config.project]
    return own, [flag for flag in flags if flag not in own]


def let_time_pass(place, **duration):
    """Move everything that was found into the past."""
    with psycopg.connect(place.admin_address) as admin:
        admin.execute(
            "update factory.drift_flag set found_at = found_at - %(passed)s, "
            "last_found_at = last_found_at - %(passed)s",
            {"passed": timedelta(**duration)},
        )


def replace_main(server, files):
    """Put a commit on main that holds exactly these files."""
    with open_clone(server) as clone:
        run_git(clone, "rm", "--quiet", "-r", ".")
        for path, text in files.items():
            (clone / path).parent.mkdir(parents=True, exist_ok=True)
            (clone / path).write_text(text)
        run_git(clone, "add", "--all", "--force")
        run_git(clone, "commit", "--quiet", "--message", "Other files")
        run_git(clone, "push", "--quiet", "origin", "HEAD:main")
