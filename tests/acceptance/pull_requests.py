"""Plays GitHub for whole stories, with a real git server folder and a stand-in for gh.

The factory runs its real factory-github command, set up as in factory.toml. GitHub
tests each commit that has a pull request, and never finishes before the reviewer has
started on that commit. So a factory that waits for GitHub first gets no result.

Each event has the number of reviews that had started by then.
"""

import json
import sys
from pathlib import Path

from interruptions import start, stop_when

from factory.workspace import run_git

COMMAND = str(Path(sys.executable).with_name("factory-github"))
# In the form of `gh run view --log-failed`, as in test_failed_check.py.
LOG = (
    "pytest\tRun tests\t2026-12-27T10:11:12.1234567Z one sum is wrong\n"
    "pytest\tRun tests\t2026-12-27T10:11:12.1234567Z "
    "##[error]Process completed with exit code 1.\n"
)
# What factory-github made of this log before this story.
SHOWN_LOG = (
    "Failed: Tests\n- pytest\n\n== Tests: pytest ==\n"
    "one sum is wrong\nError: Process completed with exit code 1."
)
RULES = {
    # The result for each pushed commit, in order. Later commits pass.
    # "none" means that GitHub gives an error, and "never" that it doesn't finish.
    "results": [],
    # How often GitHub isn't finished yet when asked after the reviewer started.
    "late_looks": 0,
    # Refuses to open a pull request "before review" of the commit, or "always".
    "refuse_opening": "",
    # The event at which GitHub hangs until it is released.
    "hold": "",
}
# This is both gh and the hook that git runs on the server after a push.
PROGRAM = """#!PYTHON
import json, pathlib, subprocess, sys, time

here = pathlib.Path("FOLDER")
arguments = sys.argv[1:]
rules = json.loads((here / "rules").read_text())


def read_lines(path):
    lines = path.read_text().splitlines() if path.exists() else []
    return [json.loads(line) for line in lines]


reviewed = [
    entry["task"]["commit_sha"]
    for entry in read_lines(here.parent / "tasks.jsonl")
    if entry["stage"] == "reviewing"
]


def note(what, commit):
    event = {"what": what, "commit": commit, "reviews": len(reviewed)}
    event["is_reviewed"] = commit in reviewed
    with (here / "events").open("a") as file:
        file.write(json.dumps(event) + "\\n")
    while rules["hold"] == what and (here / "hold").exists():
        time.sleep(0.05)


def git(*command):
    command = ["git", "-C", str(here / "remote.git"), *command]
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def find_value(name):
    return arguments[arguments.index(name) + 1]


def refuse_opening(commit):
    refused = rules["refuse_opening"]
    if refused == "always" or (refused and commit not in reviewed):
        note("refused", commit)
        sys.exit("GitHub is out of order")


if pathlib.Path(sys.argv[0]).name == "post-receive":
    for line in sys.stdin:
        _, commit, ref = line.split()
        if ref.startswith("refs/heads/story-") and commit.strip("0"):
            note("push", commit)
    sys.exit()

opened = here / "opened"
if arguments[:2] == ["pr", "list"]:
    refuse_opening(git("rev-parse", find_value("--head")))
    print(json.dumps([{"url": opened.read_text()}] if opened.exists() else []))
elif arguments[:2] == ["pr", "create"]:
    commit = git("rev-parse", find_value("--head"))
    refuse_opening(commit)
    if opened.exists():
        sys.exit("This branch already has a pull request")
    opened.write_text("https://github.com/a/b/pull/7")
    note("create", commit)
    print(opened.read_text())
elif arguments[:2] == ["pr", "merge"]:
    commit = git("rev-parse", arguments[2])
    if find_value("--match-head-commit") != commit:
        sys.exit("The branch has another commit")
    git("update-ref", "refs/heads/main", commit)
    opened.unlink()
elif arguments[:2] == ["run", "list"]:
    commit = find_value("--commit")
    note("look", commit)
    events = read_lines(here / "events")
    pushed = [event["commit"] for event in events if event["what"] == "push"]
    if commit not in pushed or not opened.exists():
        print("[]")
        sys.exit()
    number = pushed.index(commit)
    result = (rules["results"][number:] or ["success"])[0]
    if result == "none":
        sys.exit("GitHub is out of order")
    looks = [
        event
        for event in events
        if event["what"] == "look"
        and event["commit"] == commit
        and event["is_reviewed"]
    ]
    is_done = result != "never" and len(looks) > rules["late_looks"]
    check = {"databaseId": number + 1, "name": "Tests"}
    check["status"] = "completed" if is_done else "in_progress"
    check["conclusion"] = result if is_done else ""
    print(json.dumps([check]))
elif arguments[:2] == ["run", "view"]:
    print((here / "log").read_text(), end="")
else:
    sys.exit(f"The stand-in for gh has no answer to {arguments}")
"""


class Github:
    """The server, what happened on it, and the rules for how it behaves."""

    def __init__(self, factory):
        self.factory = factory
        self.folder = factory.folder / "github"
        self.remote = self.folder / "remote.git"
        self.folder.mkdir()
        self.set_rules()
        (self.folder / "log").write_text(LOG)
        self._create_server()
        self._connect_factory()

    def _create_server(self):
        address = str(self.remote)
        run_git(
            self.folder, "init", "--quiet", "--bare", "--initial-branch=main", address
        )
        (self.remote / "hooks").mkdir(exist_ok=True)
        text = PROGRAM.replace("PYTHON", sys.executable, 1)
        text = text.replace("FOLDER", str(self.folder), 1)
        for program in (self.folder / "gh", self.remote / "hooks/post-receive"):
            program.write_text(text)
            program.chmod(0o755)

    def _connect_factory(self):
        repository = self.factory.repository
        run_git(repository, "remote", "add", "origin", str(self.remote))
        run_git(repository, "push", "--quiet", "origin", "main")
        run_git(repository, "fetch", "--quiet", "origin")
        object.__setattr__(self.factory.config, "base_ref", "origin/main")
        commands = {
            "fetch": ["git", "fetch", "origin", "main"],
            "open_pull_request": [COMMAND, "open", "{branch}"]
            + ["--title", "{story_name}"],
            "check_pull_request": [COMMAND, "check", "{branch}"],
            "merge": [COMMAND, "merge", "{branch}"],
        }
        for name, command in commands.items():
            self.factory.change_command(name, command)

    def set_rules(self, **rules):
        (self.folder / "rules").write_text(json.dumps(RULES | rules))

    def list_events(self, what=None):
        path = self.folder / "events"
        lines = path.read_text().splitlines() if path.exists() else []
        events = [json.loads(line) for line in lines]
        return [event for event in events if what in (None, event["what"])]

    def list_commits(self, what="push"):
        return [event["commit"] for event in self.list_events(what)]

    def count_reviews(self, what):
        """Return how many reviews had started at each event of this kind."""
        return [event["reviews"] for event in self.list_events(what)]

    def read_main(self):
        return run_git(self.remote, "rev-parse", "main").strip()

    def stop_factory_at(self, what, logins):
        """Start the factory, and stop it while GitHub hangs at an event."""
        self.set_rules(hold=what)
        (self.folder / "hold").touch()
        process = start(self.factory, logins)

        def is_reached():
            assert process.poll() is None, f"The factory ended before: {what}"
            return self.list_events(what) != []

        stop_when(process, is_reached)
        self.release()

    def release(self):
        (self.folder / "hold").unlink(missing_ok=True)
