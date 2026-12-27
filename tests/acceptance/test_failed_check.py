"""A failed GitHub check is shown as plain text that starts with what failed.

These tests run the real factory-github command with a stand-in for gh. Its logs
have the form of `gh run view --log-failed`: job, step, and a line with its time,
separated by tabs. The tests read the text by these rules:

- A job's part starts at the last line that names the job.
- A log line stands on a line of its own, exactly as the job printed it.
- The note about a shortened log has the words "earlier" and "left out".
- The note about an empty log has the word "log" and one of "empty" or "no".
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from project import ADD, WRITE_CODE
from test_open_step import do_next, find_rows, read_attempts
from test_story_path import add_story, move_to

from factory.workspace import run_git

BYTES_KEPT = 4000
CHECK_COMMAND = [str(Path(sys.executable).with_name("factory-github")), "check"]
TIME = "2026-12-27T10:11:12.1234567Z"
GITHUB_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z")
SHORTENED = re.compile(r"\bearlier\b.*\bleft out\b", re.IGNORECASE)
EMPTY_LOG = re.compile(
    r"\b(empty|no)\b.*\blog\b|\blog\b.*\bempty\b", flags=re.IGNORECASE
)
EXIT_ERROR = "##[error]Process completed with exit code 1."
SHOWN_EXIT_ERROR = "Error: Process completed with exit code 1."

GH = """#!{python}
import json, pathlib, sys
here = pathlib.Path({folder!r})
arguments = sys.argv[1:]
if arguments[:2] == ["run", "list"]:
    # One answer for each time it looks, and then the last one again.
    looks = json.loads((here / "looks").read_text())
    print(json.dumps(looks[0]))
    (here / "looks").write_text(json.dumps(looks[1:] or looks))
elif arguments[:2] == ["run", "view"] and "--log-failed" in arguments:
    [number] = [argument for argument in arguments if argument.isdigit()]
    sys.stdout.buffer.write((here / f"log-{{number}}").read_bytes())
else:
    sys.exit(f"The stand-in for gh has no answer to {{arguments}}")
"""


@pytest.fixture
def fail_checks(tmp_path, monkeypatch):
    """Make GitHub report failed checks, given the log of each. Later ones pass."""
    folder = tmp_path / "github"
    folder.mkdir()
    program = folder / "gh"
    program.write_text(GH.format(python=sys.executable, folder=str(folder)))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")

    def write_answers(logs, conclusion="failure"):
        failed = []
        for number, (check, log) in enumerate(logs.items(), 1):
            (folder / f"log-{number}").write_text(log, encoding="utf-8")
            failed.append(describe_check(number, check, conclusion))
        passed = [describe_check(99, "Spelling", "success")]
        (folder / "looks").write_text(json.dumps([passed + failed, passed]))

    return write_answers


@pytest.fixture
def read_failure(tmp_path, fail_checks):
    """Return a function that gives the text for failed checks with these logs."""
    repository = tmp_path / "work"
    repository.mkdir()
    run_git(repository, "init", "--quiet", "--initial-branch=story-1")
    run_git(repository, "commit", "--quiet", "--allow-empty", "--message", "Start")

    def read(logs, conclusion="failure"):
        fail_checks(logs, conclusion)
        result = subprocess.run(
            [*CHECK_COMMAND, "story-1"],
            cwd=repository,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 1, result.stderr.decode()
        assert len(result.stdout) <= BYTES_KEPT
        return result.stdout.decode()

    return read


def describe_check(number, name, conclusion):
    return {
        "databaseId": number,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
    }


def write_log(job, lines, step="Run tests"):
    """Write lines the way gh prints the log of a failed job."""
    return "".join(f"{job}\t{step}\t{TIME} {line}\n" for line in lines)


def number_lines(count, text="collected"):
    return [f"{text} {number}" for number in range(1, count + 1)]


def read_parts(text, jobs):
    """Return the lines from the last one that names a job, for each job."""
    parts = {}
    current = None
    for line in text.split("\n"):
        named = [job for job in jobs if job in line]
        if named:
            current = named[-1]
            parts[current] = []
        if current:
            parts[current].append(line)
    assert sorted(parts) == sorted(jobs), f"Not every job is named in: {text}"
    return parts


def assert_shown_in_order(lines, expected):
    assert [line for line in lines if line in expected] == expected


def assert_named_first(text, names, first_log_text):
    start, found, _ = text.partition(first_log_text)
    assert found, f"No log in: {text}"
    assert [name for name in names if name not in start] == []


def is_shortened(lines):
    return any(SHORTENED.search(line) for line in lines)


def test_the_text_names_every_failed_check_and_job_before_any_log(read_failure):
    test_jobs = [f"pytest (3.{minor}, ubuntu-latest)" for minor in range(10, 15)]
    style_jobs = ["ruff check", "ruff format"]
    lines = [*number_lines(400), EXIT_ERROR]
    text = read_failure(
        {
            "Tests": "".join(write_log(job, lines) for job in test_jobs),
            "Style": "".join(write_log(job, lines) for job in style_jobs),
        }
    )

    jobs = test_jobs + style_jobs
    assert_named_first(text, ["Tests", "Style", *jobs], "collected")
    assert "Spelling" not in text
    for job, part in read_parts(text, jobs).items():
        assert SHOWN_EXIT_ERROR in part, f"Nothing is left of the log of {job}"
        assert is_shortened(part), f"No note about the log of {job}"


def test_each_job_has_its_plain_log_lines_under_its_name(read_failure):
    first_log = (
        # GitHub starts each log with an invisible byte order mark.
        f"pytest (3.12)\tCheck types\t\ufeff{TIME} ##[group]Run uv run mypy\n"
        + write_log(
            "pytest (3.12)",
            [
                "\x1b[36;1muv run mypy --strict\x1b[0m",
                "##[endgroup]",
                "##[warning]The cache is old",
                "##[error]One type is wrong",
            ],
            step="Check types",
        )
        + write_log(
            "pytest (3.12)",
            [
                "def test_adds():",
                "    result = add(1, 2)",
                "",
                "\x1b[1m\x1b[31mE       assert 4 == 3\x1b[0m",
                "\tname\tvalue",
                "\x1b[38;5;196m  FAILED\x1b[0m test_add.py",
                EXIT_ERROR,
            ],
        )
    )
    second_log = write_log("ruff", ["calculator.py:1:1", "  unused import", EXIT_ERROR])
    text = read_failure({"Tests": first_log + second_log})

    assert "\x1b" not in text
    assert "\ufeff" not in text
    assert "##[" not in text
    assert not GITHUB_TIME.search(text)
    assert not is_shortened([text])
    parts = read_parts(text, ["pytest (3.12)", "ruff"])
    expected = [
        "Run uv run mypy",
        "uv run mypy --strict",
        "Error: One type is wrong",
        "def test_adds():",
        "    result = add(1, 2)",
        "E       assert 4 == 3",
        "\tname\tvalue",
        "  FAILED test_add.py",
        SHOWN_EXIT_ERROR,
    ]
    assert_shown_in_order(parts["pytest (3.12)"], expected)
    assert any(line.endswith("The cache is old") for line in parts["pytest (3.12)"])
    expected = ["calculator.py:1:1", "  unused import", SHOWN_EXIT_ERROR]
    assert_shown_in_order(parts["ruff"], expected)


def test_jobs_with_the_same_name_in_two_checks_have_their_own_parts(read_failure):
    text = read_failure(
        {
            "Tests": write_log("on-linux", ["one sum is wrong", EXIT_ERROR]),
            "Packages": write_log("on-linux", ["one file is missing", EXIT_ERROR]),
        }
    )

    assert_named_first(text, ["Tests", "Packages", "on-linux"], "one ")
    lines = text.split("\n")
    assert lines.count(SHOWN_EXIT_ERROR) == 2
    positions = [
        lines.index(line)
        for line in ("one sum is wrong", "one file is missing")
        if line in lines
    ]
    assert len(positions) == 2
    between = lines[min(positions) : max(positions)]
    assert any("on-linux" in line for line in between)


def test_a_part_ends_at_the_last_error_line(read_failure):
    clean_up = ["Post job cleanup.", "##[warning]Node is old"]
    clean_up += number_lines(400, "Removing file")
    log = [
        "before the errors",
        "##[error]The first sum is wrong",
        "between the errors",
        "##[error]The second sum is wrong",
        *clean_up,
    ]
    text = read_failure({"Tests": write_log("pytest", log) + write_log("mypy", log)})

    for part in read_parts(text, ["pytest", "mypy"]).values():
        expected = [
            "before the errors",
            "Error: The first sum is wrong",
            "between the errors",
            "Error: The second sum is wrong",
        ]
        assert_shown_in_order(part, expected)
        assert not is_shortened(part)
    for left_out in ("Post job cleanup", "Node is old", "Removing file"):
        assert left_out not in text


def test_a_log_without_an_error_line_shows_its_end(read_failure):
    lines = [*number_lines(600), "still waiting for the server"]
    text = read_failure({"Tests": write_log("pytest", lines)}, conclusion="timed_out")

    assert_named_first(text, ["Tests", "pytest"], "collected")
    part = read_parts(text, ["pytest"])["pytest"]
    assert_shown_in_order(part, ["collected 600", "still waiting for the server"])
    assert "collected 1" not in part
    assert is_shortened(part)


@pytest.mark.parametrize("text_of_line", ["plain words", "é → ✗ │ ünï", "😀😀😀😀😀😀"])
def test_a_long_log_keeps_its_last_lines_and_says_so(read_failure, text_of_line):
    long_log = [*number_lines(500, text_of_line), EXIT_ERROR, "Post job cleanup."]
    short_log = ["one short line", "another short line", EXIT_ERROR]
    text = read_failure(
        {"Tests": write_log("pytest", long_log) + write_log("mypy", short_log)}
    )

    parts = read_parts(text, ["pytest", "mypy"])
    kept = [line for line in parts["pytest"] if line in long_log]
    assert kept, "No line of the long log is left"
    assert len(kept) < 500
    assert kept == long_log[500 - len(kept) : 500]
    assert SHOWN_EXIT_ERROR in parts["pytest"]
    assert is_shortened(parts["pytest"])
    assert_shown_in_order(parts["mypy"], [*short_log[:2], SHOWN_EXIT_ERROR])
    assert not is_shortened(parts["mypy"])


def test_a_log_that_fits_is_shown_whole(read_failure):
    lines = number_lines(200)
    text = read_failure({"Tests": write_log("pytest", [*lines, EXIT_ERROR])})

    part = read_parts(text, ["pytest"])["pytest"]
    assert_shown_in_order(part, [*lines, SHOWN_EXIT_ERROR])
    assert not is_shortened(part)


def test_a_job_with_one_very_long_line_keeps_some_of_it(read_failure):
    very_long = write_log("pytest", ["##[error]" + "é" * 6000])
    text = read_failure({"Tests": very_long + write_log("mypy", [EXIT_ERROR])})

    parts = read_parts(text, ["pytest", "mypy"])
    assert "é" * 100 in "\n".join(parts["pytest"])
    assert SHOWN_EXIT_ERROR in parts["mypy"]


def test_an_empty_log_is_mentioned(read_failure):
    text = read_failure(
        {"Tests": write_log("pytest", ["wrong sum", EXIT_ERROR]), "Packages": ""}
    )

    assert_named_first(text, ["Tests", "Packages", "pytest"], "wrong sum")
    lines = text.split("\n")
    mentions = [number for number, line in enumerate(lines) if EMPTY_LOG.search(line)]
    assert mentions, f"No mention of an empty log in: {text}"
    names = ("Tests", "Packages", "pytest")
    for mention in mentions:
        before = lines[: mention + 1]
        naming = [line for line in before if any(name in line for name in names)]
        assert "Packages" in naming[-1], "It is unclear which log is empty"


def test_lines_in_an_unknown_form_are_kept(read_failure):
    log = (
        write_log("pytest", ["collected 1 item"])
        + "a line without a job\n"
        + "a line with\tone tab\n"
        + "pytest\tRun tests\ta line without a time\n"
        + write_log("pytest", [EXIT_ERROR])
    )
    text = read_failure({"Tests": log, "Packages": "a log of only this line\n"})

    lines = text.split("\n")
    assert "collected 1 item" in lines
    assert SHOWN_EXIT_ERROR in lines
    for unknown in (
        "a line without a job",
        "a line with\tone tab",
        "a line without a time",
        "a log of only this line",
    ):
        assert unknown in text


def read_exact_text(element):
    """Return an element's text with its spaces and line breaks."""
    return "".join(
        child if isinstance(child, str) else read_exact_text(child)
        for child in element.children
    )


def run_with_one_failed_check(factory, fail_checks, log):
    """Build a story whose first pull request check fails and second passes."""
    fail_checks({"Tests": log})
    factory.change_command("check_pull_request", [*CHECK_COMMAND, "{branch}"])
    second_build = {"write": {"calculator.py": "# Adds.\n" + ADD}}
    factory.run(building=[WRITE_CODE, second_build])


def test_the_opened_step_and_the_lead_get_the_same_text(story, fail_checks):
    lines = [*number_lines(500, "    <é> & 😀"), EXIT_ERROR, "Post job cleanup."]
    log = write_log("pytest", lines) + write_log("mypy", lines)
    run_with_one_failed_check(story, fail_checks, log)

    assert ("demo", 0, "failed") in story.list_stages()
    _, second_task = story.list_tasks("building")
    [text] = second_task["task"]["verdicts"][-1]["evidence"]["problems"]
    assert_named_first(text, ["Tests", "pytest", "mypy"], "<é>")
    for part in read_parts(text, ["pytest", "mypy"]).values():
        assert_shown_in_order(part, ["    <é> & 😀 500", SHOWN_EXIT_ERROR])
    assert "Post job cleanup." not in text
    row = find_rows(story)["Pull request and demo"]
    assert text.strip() in read_exact_text(row)


def test_attempts_from_before_keep_their_raw_text(factory, fail_checks):
    raw_lines = ["##[group]Run", "\x1b[31m  wrong sum\x1b[0m", EXIT_ERROR, "Clean up"]
    raw_log = write_log("pytest", raw_lines)
    old_text = f"Failed: Tests\n{raw_log}"
    add_story(factory, "Old story")
    move_to(factory, "demo")
    reason = "The pull request's checks failed"
    asked = {"stage_if_approved": "building"}
    do_next(factory, "waiting_on_owner", reason, [old_text], **asked)
    add_story(factory, "New story")
    run_with_one_failed_check(factory, fail_checks, raw_log)

    [old_attempt] = read_attempts(factory, "demo", "Old story")
    shown = re.escape(f"{reason} {' '.join(old_text.split())}")
    facts = r"· \d+ s · No cost recorded"
    assert re.fullmatch(rf": Asked you {facts} {shown}", old_attempt.strip())
    old_row = find_rows(factory, "Old story")["Pull request and demo"]
    assert old_text in read_exact_text(old_row)

    new_attempt = read_attempts(factory, "demo", "New story")[0]
    assert "Sent back" in new_attempt
    assert f"wrong sum {SHOWN_EXIT_ERROR}" in new_attempt
    assert "Clean up" not in new_attempt
