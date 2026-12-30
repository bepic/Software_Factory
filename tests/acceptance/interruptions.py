"""Starts the factory as its owner does, and stops it or puts it to sleep.

A sleeping computer is played by freezing the factory and everything it started.
As in a real sleep, the factory's own regular check then comes much too late.
"""

import json
import os
import signal
import subprocess
import sys
import time

import psycopg
from project import run_command, write_settings

NOTE = (
    "An earlier run of this step was interrupted. These files are its unfinished "
    "work. Nobody has checked them, and a file can be half-written. Read each one. "
    "Keep what is right, and change or delete the rest."
)
# An agent that has told its tokens and then goes on for longer than any test.
STILL_BUSY = {"say": [{"usage": {"input_tokens": 42}}], "sleep": 60}
# Lets the next agent leave a copy of the files it was given.
COPY_FILES = {"shell": "cp -R . ../../seen"}
# An agent that waits until the test lets it go on.
WAIT = "touch ../../reached; while [ ! -e ../../released ]; do sleep 0.05; done"
# More than the 30 seconds that count as a sleep, whatever the check's own rhythm.
SECONDS_ASLEEP = 40


def start(story, logins):
    settings = write_settings(story.folder / "factory.toml", story.config)
    command = [sys.executable, "-m", "factory.command", "--config", settings, "run"]
    environment = os.environ | {"FACTORY_RUNNER_URL": logins.runner}
    return subprocess.Popen(command, env=environment)


def run_to_the_end(story, logins):
    result = run_command(story, logins, "run")
    assert result.returncode == 0, f"The factory did not finish: {result.stderr}"


def stop_during(story, logins, stage, how=signal.SIGKILL):
    """Start the factory, and stop it while the agent of a stage is busy."""
    known = len(story.list_runs())
    process = start(story, logins)

    def is_busy():
        assert process.poll() is None, f"The factory ended before the {stage} agent"
        new_runs = story.list_runs()[known:]
        return any(run["stage"] == stage and run["input_tokens"] for run in new_runs)

    stop_when(process, is_busy, how)


def stop_when(process, is_time, how=signal.SIGKILL):
    try:
        wait_until(is_time)
        process.send_signal(how)
    except BaseException:
        process.kill()
        raise
    finally:
        process.wait()


def stop_before_the_result(story, logins, admin_address):
    """Let a waiting agent go on, and stop the factory as it records the result."""
    process = start(story, logins)
    with psycopg.connect(admin_address) as admin:

        def list_blocked():
            return admin.execute(
                "select pid from pg_locks where not granted "
                "and relation = 'factory.verdict'::regclass"
            ).fetchall()

        wait_until((story.folder / "reached").exists)
        # Nobody can add a verdict now, but everything before it still works.
        admin.execute("lock table factory.verdict in exclusive mode")
        (story.folder / "released").touch()
        stop_when(process, list_blocked)
        for (backend,) in list_blocked():
            admin.execute("select pg_terminate_backend(%s)", [backend])
        wait_until(lambda: not list_blocked())


def run_with_a_sleep(story, logins):
    """Run to the end, with a sleep once something waits to be let go on."""
    process = start(story, logins)
    try:
        wait_until((story.folder / "reached").exists)
        process.send_signal(signal.SIGSTOP)
        os.kill(process.pid, signal.SIGSTOP)
        asleep = [process.pid, *filter(freeze, list_descendants(process.pid))]
        time.sleep(SECONDS_ASLEEP)
        (story.folder / "released").touch()
        for number in asleep:
            os.kill(number, signal.SIGCONT)
        exit_code = process.wait(90)
    finally:
        process.kill()
        process.wait()
    assert exit_code == 0


def freeze(process_id):
    """Freeze a program that the factory started. False if it has already ended."""
    try:
        os.kill(process_id, signal.SIGSTOP)
    except ProcessLookupError:
        return False
    return True


def list_descendants(process_id):
    rows = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    parents = {int(child): int(parent) for child, parent in map(str.split, rows)}
    found = [process_id]
    for number in found:
        found += [child for child, parent in parents.items() if parent == number]
    return found[1:]


def list_continued(story):
    """Name the stage and turn of each agent that was told about kept files."""
    turns = {}
    continued = []
    for line in (story.folder / "tasks.jsonl").read_text().splitlines():
        entry = json.loads(line)
        turn = turns.get(entry["stage"], 0)
        turns[entry["stage"]] = turn + 1
        if NOTE in read_words(entry["task"]):
            continued.append((entry["stage"], turn))
    return continued


def read_task(story, stage, turn):
    return read_words(story.list_tasks(stage)[turn]["task"])


def read_words(value):
    """Return all text in a task, whatever fields it is in."""
    if isinstance(value, dict):
        return "\n".join(f"{name}\n{read_words(value[name])}" for name in value)
    if isinstance(value, list):
        return "\n".join(read_words(entry) for entry in value)
    return str(value)


def count_interruptions(story):
    """Count how often the ledger says a step was put back in the queue."""
    events = story.read(
        "select * from factory.job_event "
        "where from_state = 'claimed' and to_state = 'queued'"
    )
    return len(events)


def wait_until(is_true, seconds=45):
    deadline = time.monotonic() + seconds
    while not is_true():
        assert time.monotonic() < deadline, "It never happened"
        time.sleep(0.05)
