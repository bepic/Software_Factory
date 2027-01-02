"""Lets main change, or its repo break, while the factory is at work.

A talk with the planner stays open here, so that a test can act between two messages.
"""

import os
import select
import subprocess
import sys
import time

from project import write_settings

PROMPT = "\n> "
SECONDS_TO_ANSWER = 60


def start_command(place, *arguments, **variables):
    """Start a command of the owner, and leave it running."""
    settings = write_settings(place.folder / "factory.toml", place.config)
    logins = {
        "FACTORY_OWNER_URL": place.logins.owner,
        "FACTORY_RUNNER_URL": place.logins.runner,
        "FACTORY_AGENT_URL": place.logins.agent,
        # So that words on both outputs arrive in the order in which they were said.
        "PYTHONUNBUFFERED": "1",
    }
    with place.environment():
        environment = os.environ | logins | variables
    return subprocess.Popen(
        [sys.executable, "-m", "factory.command", "--config", settings, *arguments],
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )


class Talk:
    """An open talk with the planner, as the owner has it in a terminal."""

    def __init__(self, place, workstream, **variables) -> None:
        self.process = start_command(place, "plan", workstream, **variables)

    def __enter__(self):
        self._read_answer()
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.communicate()

    def say(self, message):
        """Send a message, and return all that is shown before the next prompt."""
        self.process.stdin.write(f"{message}\n")
        self.process.stdin.flush()
        return self._read_answer()

    def finish(self):
        """Press Ctrl-D, and return the exit code."""
        self.process.communicate(timeout=SECONDS_TO_ANSWER)
        return self.process.returncode

    def _read_answer(self):
        output = self.process.stdout.fileno()
        deadline = time.monotonic() + SECONDS_TO_ANSWER
        shown = b""
        while not shown.endswith(PROMPT.encode()):
            left = max(0, deadline - time.monotonic())
            ready, _, _ = select.select([output], [], [], left)
            assert ready, f"The talk stopped answering: {shown.decode()}"
            part = os.read(output, 4096)
            assert part, f"The talk has ended: {shown.decode()}"
            shown += part
        return shown.decode().removesuffix(PROMPT).strip()


class Connection:
    """The connection to a project's repo, which a test can cut and repair.

    Git itself is sent to a port where nothing listens, so its words are real.
    """

    def __init__(self, place) -> None:
        self._settings = place.folder / "git_settings"
        self._cut = place.folder / "git_settings_when_cut"
        self._cut.write_text(
            f'[url "http://127.0.0.1:1/garden.git"]\n\tinsteadOf = "{place.server}"\n'
        )
        self.repair()
        self.variables = {"GIT_CONFIG_GLOBAL": str(self._settings)}
        # The same as cut(), for an agent to do in the middle of a run.
        self.cut_in_shell = f"cp '{self._cut}' '{self._settings}'"

    def cut(self):
        self._settings.write_text(self._cut.read_text())

    def repair(self):
        self._settings.write_text("")


def merge_in_shell(server, change):
    """Return the shell command that changes main on the server.

    An agent runs it, so that main changes in the middle of a run. The change is a
    shell command too, and happens in a clone that the factory doesn't know.
    """
    return (
        f"(cd \"$(mktemp -d -p '{server.parent}')\" && "
        f"git clone --quiet '{server}' . && {change} && git add --all && "
        "git -c user.name=Test -c user.email=test@localhost "
        "commit --quiet --message Merged && git push --quiet origin HEAD:main)"
    )
