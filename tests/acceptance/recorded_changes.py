"""Changes a factory of its own, starts it, and finds its changes on the saved page.

The factory under test is a folder with a copy of the real code, as /opt/factory is in
the container. `factory run` starts in it, with the settings that lie in it. The
project's repository holds the same files on its main branch.

The tests read the card "Factory health" by these rules, on top of those in
health_card.py:

- The diamond is the character ◆ in an element of its own. In the row, "last change"
  is in its text, aria-label or title, or beside it.
- "How it went after each change" is the <summary> of a <details> element in the card.
- In it, a change reads as in the story's example: "◆", its name, "since" and its time,
  then the marks of its stories, then the stories with trouble.
- A small box is a link with a mark in it, to the entry of its story.
"""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from finished_stories import AT_COST_LIMIT, Run, add_finished, attempt, pass_until
from health_card import find_card, list_boxes
from project import write_settings
from test_story_explains_itself import TIME
from test_story_path import add_story

from factory.workspace import run_git

ROOT = Path(__file__).parents[2]
OWN_FILES = ("factory.toml", "pyproject.toml", "uv.lock", "agents", "src")
CHANGES_FOLD = "How it went after each change"
OPENING = "After a change doesn't always mean because of it."
OLDER = "Before changes were recorded"
NOT_IN_GIT = "A change that isn't in git"
COST_LIMIT = "The reviewer reached its cost limit and was stopped."


class InstalledFactory:
    """The folder that the factory runs from, and the repository it comes from."""

    def __init__(self, factory, logins):
        self.factory = factory
        self.logins = logins
        self.folder = factory.folder / "installed"
        self.repository = factory.repository
        self.pull_requests = 0
        self._add_to_repository()
        self.install()

    def _add_to_repository(self):
        for name in OWN_FILES[1:]:
            copy(ROOT / name, self.repository / name)
        write_settings(self.repository / "factory.toml", self.factory.config)
        # The project's linter has other rules than the factory's own code follows.
        self.commit("Add the factory", {"ruff.toml": 'extend-exclude = ["src"]\n'})

    def commit(self, message, files):
        """Add text to files in the repository, and commit that on this branch."""
        for path, text in files.items():
            add_text(self.repository / path, text)
        run_git(self.repository, "add", "--all")
        run_git(self.repository, "commit", "--quiet", "--message", message)

    def change_by_hand(self, title):
        files = {"agents/lead.md": f"# {title}\n"}
        self.commit(f"{title}\n\nThis is why.", files)

    def merge_pull_request(self, title, *paths):
        """Merge a branch with two commits, as GitHub does.

        The message is worded as in this repository's own history: "Merge pull request
        #37 from bepic/story-33", an empty line, and the title.
        """
        self.pull_requests += 1
        number = self.pull_requests
        paths = paths or ("agents/reviewer.md",)
        run_git(self.repository, "checkout", "--quiet", "-b", "proposed")
        for step in ("Test", "Build"):
            text = f"# {step} of {number}\n"
            self.commit(f"{step}: {title}", dict.fromkeys(paths, text))
        run_git(self.repository, "checkout", "--quiet", "main")
        message = f"Merge pull request #{number} from bepic/story-{number}\n\n{title}"
        run_git(self.repository, "merge", "--no-ff", "-m", message, "proposed")
        run_git(self.repository, "branch", "-D", "proposed")

    def install(self):
        """Copy the files on the main branch, as `./factory start` does."""
        for name in OWN_FILES:
            copy(self.repository / name, self.folder / name)

    def run(self):
        """Start the installed factory, and do what is queued."""
        result = subprocess.run(
            [sys.executable, "-m", "factory.command", "run"],
            cwd=self.folder,
            env=os.environ
            | {
                "FACTORY_RUNNER_URL": self.logins.runner,
                "PYTHONPATH": str(self.folder / "src"),
                # The container has no compiled files among the factory's own.
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def update(self, title, *paths):
        """Merge a pull request, install it and start the factory with it."""
        self.merge_pull_request(title, *paths)
        self.install()
        self.run()


def copy(source, target):
    if source.is_dir():
        shutil.rmtree(target, ignore_errors=True)
        ignored = shutil.ignore_patterns("__pycache__")
        shutil.copytree(source, target, ignore=ignored)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def add_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        file.write(text)


def add_stopped(factory, name, *limits):
    """Merge a story whose reviewer was stopped at these limits first."""
    add_story(factory, name)
    for limit in limits or (AT_COST_LIMIT,):
        pass_until(factory, "reviewing")
        stopped = Run("killed", limit, charge="1.92")
        again = {"stage_if_approved": "reviewing"}
        attempt(factory, "blocked", stopped, reason=limit, **again)
        factory.answer(approved=True)
    pass_until(factory)


def add_stories(factory, name, troubles):
    """Finish a story for each of these, where 1 means trouble at the review."""
    for number, has_trouble in enumerate(troubles, 1):
        add = add_stopped if has_trouble else add_finished
        add(factory, f"{name} {number}")


@dataclass(frozen=True)
class Change:
    name: str
    time: str
    marks: str
    rest: str


def find_changes_fold(page):
    for element in find_card(page).list_elements():
        if element.tag == "details":
            summaries = [e for e in element.list_elements() if e.tag == "summary"]
            if summaries and summaries[0].read_text() == CHANGES_FOLD:
                return element
    raise AssertionError(f'The card has no fold "{CHANGES_FOLD}"')


def read_changes_fold(page):
    """Return the text below the summary, without spaces before dots and commas."""
    text = find_changes_fold(page).read_text().removeprefix(CHANGES_FOLD).strip()
    return re.sub(r" ([.,:])", r"\1", text)


def read_changes(page):
    """List the changes in the fold, from the top down."""
    changes, _, _ = read_changes_fold(page).partition(OLDER)
    return [read_change(text.strip()) for text in changes.split("◆")[1:]]


def read_change(text):
    found = re.fullmatch(rf"(.*?) since ({TIME})(.*)", text)
    assert found, f"A change doesn't read as in the example: {text}"
    return Change(found[1], found[2], *split_marks(found[3]))


def read_older(page):
    """Return the marks of the stories before the first change, and what follows."""
    _, heading, text = read_changes_fold(page).partition(OLDER)
    assert heading, f'The fold has no "{OLDER}"'
    return split_marks(text)


def split_marks(text):
    marks = re.match(r"[✓!\s]*", text)[0]
    return "".join(marks.split()), text[len(marks) :].strip()


def list_small_boxes(page):
    """List the id that each small box leads to and its mark, from the top down."""
    links = [e for e in find_changes_fold(page).list_elements() if e.tag == "a"]
    return [
        (link.attributes["href"].removeprefix("#"), link.read_text())
        for link in links
        if link.read_text() in ("✓", "!")
    ]


def read_story_name(page, entry_id):
    """Return the heading of the entry that a small box opens."""
    inside = page.find(entry_id).list_elements()
    return next(e.read_text() for e in inside if e.tag == "h3")


def read_row(page):
    """Return the marks in the row of boxes with the diamond, such as "✓✓◆!"."""
    in_card = find_card(page).list_elements()
    folds = [element for element in in_card if element.tag == "details"]
    folded = {inside for fold in folds for inside in fold.list_elements()}
    shown = set(page.list_shown()) - folded
    marks = {box.link: box.mark for box in list_boxes(page)}
    row = ""
    for element in in_card:
        if element in marks:
            row += marks[element]
        elif element in shown and "◆" in read_own_text(element):
            assert "last change" in read_labels(page.parents[element])
            row += "◆"
    return row


def read_own_text(element):
    return "".join(child for child in element.children if isinstance(child, str))


def read_labels(element):
    """Return the text of an element, with the names given to what is in it."""
    names = [
        inside.attributes.get(name) or ""
        for inside in element.list_elements()
        for name in ("aria-label", "title")
    ]
    return " ".join([element.read_text(), *names])
