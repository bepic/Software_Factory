"""Refused tests are in the test writer's folder again, to be corrected.

Real stories run here with stand-in agents: the first entry for a stage is what its
agent does on its first turn, and so on. From its second turn on, a test writer
first leaves a copy of the folder that it was given, so a test can look into it.
"""

from pathlib import Path

import pytest
from interruptions import (
    NOTE,
    STILL_BUSY,
    WAIT,
    list_continued,
    read_words,
    run_to_the_end,
    start,
    stop_during,
    stop_when,
)
from project import NEW_TEST

from factory import ledger
from factory.runner import run_until_idle
from factory.workspace import run_git

ABOUT = (
    "The factory refused these test files. They are in your folder again, exactly as "
    "they were refused. `problems` says what is wrong. Correct what causes it, and "
    "leave the rest as it is. The factory checks all of these files again."
)
SHARED = "tests/acceptance/shared.py"
ONE = "tests/acceptance/test_one.py"
TWO = "tests/acceptance/test_two.py"
LOOSE = "tests/acceptance/test_loose.py"
OLD = "tests/acceptance/test_old.py"
GONE = "tests/acceptance/test_gone.py"
WRONG_STEP = "import calculator\n\n\ndef find_add():\n    return calculator.add\n"
RIGHT_STEP = (
    "import calculator\n\n\ndef find_add():\n"
    '    add = getattr(calculator, "add", None)\n'
    '    assert add is not None, "calculator can\'t add"\n'
    "    return add\n"
)
IMPORT_STEP = "from shared import find_add\n\n\n"
REFUSED = {
    SHARED: WRONG_STEP,
    ONE: IMPORT_STEP + "def test_one():\n    assert find_add()(1, 1) == 2\n",
    TWO: IMPORT_STEP + "def test_two():\n    assert find_add()(2, 2) == 4\n",
}
CORRECTION = {SHARED: RIGHT_STEP}
WRONG_REASON = "test_one fails for the wrong reason"
PASSES_ALREADY = "def test_loose():\n    assert True\n"
PASSING_PROBLEM = "test_loose is passed before the build"
OVERSPENT = [{"usage": {"input_tokens": 9, "estimated_cost_usd": 1.5}}]
MERGED = ("architecture_record", 0, "passed")


def look_and_change(story, turn, files=None, delete="", then="true"):
    """Copy the folder as it was given, and only then write and delete files."""
    changes = story.folder / f"changes{turn}"
    changes.mkdir()
    for path, text in (files or {}).items():
        (changes / path).parent.mkdir(parents=True, exist_ok=True)
        (changes / path).write_text(text)
    steps = [
        f"cp -R . ../../seen{turn}",
        f"cp -R ../../changes{turn}/. .",
        f"rm -f {delete}",
        then,
    ]
    return {"shell": " && ".join(steps)}


def go_on(story):
    run_until_idle(story.runner, story.config)


def read_seen_tests(story, turn):
    """Return the acceptance tests that a test writer was given."""
    seen = story.folder / f"seen{turn}"
    files = seen.glob("tests/acceptance/*.py")
    return {str(file.relative_to(seen)): file.read_text() for file in files}


def read_task(story, turn):
    tasks = story.list_tasks("test_writing")
    assert len(tasks) > turn, f"The test writer had only {len(tasks)} turns"
    return tasks[turn]["task"]


def check_refused_tests(story, turn, files, problem):
    """Check that a test writer got exactly these refused files, and what is wrong."""
    task = read_task(story, turn)
    refused = task.get("refused_tests")
    assert refused is not None, "The task doesn't tell about the refused tests"
    assert set(refused) == {"about", "files", "problems"}
    assert refused["about"] == ABOUT
    assert problem in read_words(refused["problems"])
    listed = read_words(refused["files"])
    assert [path for path in files if path not in listed] == []
    assert NOTE not in read_words(task)
    assert read_seen_tests(story, turn) == files


def list_locked(story):
    """Name the files that were locked when the tests were accepted."""
    return {
        path
        for verdict in story.read("select * from factory.verdict")
        for path in verdict["evidence"].get("locked_tests", {})
    }


def test_the_refused_files_come_back_and_are_all_locked(story):
    """Refused files, or what happened to older tests, are lost or not locked."""
    old_test = "def test_old():\n    assert True\n"
    for path in (OLD, GONE):
        (story.repository / path).parent.mkdir(exist_ok=True)
        (story.repository / path).write_text(old_test)
    run_git(story.repository, "add", "--all")
    run_git(story.repository, "commit", "--quiet", "--message", "Older tests")
    start_commit = run_git(story.repository, "rev-parse", "main")
    new_test = "\n\ndef test_zero():\n    assert find_add()(0, 0) == 0\n"
    refused = REFUSED | {OLD: IMPORT_STEP + old_test + new_test}
    write_commit = "git rev-parse HEAD > ../../commit"
    story.run(
        test_writing=[
            {"write": refused, "shell": f"rm {GONE}"},
            look_and_change(story, 1, CORRECTION, then=write_commit),
        ]
    )

    check_refused_tests(story, 1, refused, WRONG_REASON)
    assert GONE in read_words(read_task(story, 1)["refused_tests"]["files"])
    assert (story.folder / "commit").read_text() == start_commit
    assert story.list_stages()[1:3] == [
        ("test_writing", 0, "failed"),
        ("test_writing", 1, "passed"),
    ]
    assert list_locked(story) == set(refused)
    assert "refused_tests" not in story.list_tasks("building")[0]["task"]
    assert story.list_stages()[-1] == MERGED
    assert story.read("select detail from factory.drift_flag") == []


@pytest.mark.parametrize(
    ("untouched", "problem"),
    [
        (PASSES_ALREADY, PASSING_PROBLEM),
        ("import os\n" + NEW_TEST, "linter failed"),
        (NEW_TEST + "\n\n", "format check failed"),
    ],
    ids=["passes already", "linter", "format"],
)
def test_a_file_that_was_not_corrected_is_checked_too(story, untouched, problem):
    """Only the files that the second attempt touched are checked."""
    story.run(
        test_writing=[
            {"write": REFUSED | {LOOSE: untouched}},
            look_and_change(story, 1, CORRECTION),
        ]
    )

    assert story.list_stages()[-1] == ("test_writing", 1, "waiting_on_owner")
    problems = read_words(story.last_verdict()["evidence"]["problems"])
    assert problem in problems
    assert WRONG_REASON not in problems


def test_an_answer_without_a_correction_is_refused_again(story):
    """The factory believes "passed", or takes unchanged files for no tests."""
    story.run(test_writing=[{"write": REFUSED}, {}])

    assert story.list_stages()[1:] == [
        ("test_writing", 0, "failed"),
        ("test_writing", 1, "waiting_on_owner"),
    ]
    problems = read_words(story.last_verdict()["evidence"]["problems"])
    assert WRONG_REASON in problems


def test_after_a_second_refusal_the_newest_files_come_back(story):
    """The next attempt gets the files or problems of the first refusal."""
    added = CORRECTION | {LOOSE: PASSES_ALREADY}
    story.run(
        test_writing=[
            {"write": REFUSED},
            look_and_change(story, 1, added, delete=TWO),
            look_and_change(story, 2, delete=LOOSE),
        ]
    )
    assert story.list_stages()[-1] == ("test_writing", 1, "waiting_on_owner")

    story.answer(approved=True)
    go_on(story)

    newest = {ONE: REFUSED[ONE]} | added
    check_refused_tests(story, 2, newest, PASSING_PROBLEM)
    problems = read_words(read_task(story, 2)["refused_tests"]["problems"])
    assert WRONG_REASON not in problems
    assert list_locked(story) == {SHARED, ONE}
    assert story.list_stages()[-1] == MERGED


def test_a_stop_before_the_test_writer_starts_loses_no_refused_file(story, logins):
    """The refused files are gone, or count as unfinished work, after an early stop."""
    # Installing comes before the test writer. It waits once the first one has run.
    install = f"if [ -e ../../hold ]; then {WAIT}; fi"
    story.change_command("install", ["sh", "-c", install])
    story.write_script(
        test_writing=[
            {"write": REFUSED, "shell": "touch ../../hold"},
            look_and_change(story, 1, CORRECTION),
        ]
    )
    stop_when(start(story, logins), (story.folder / "reached").exists)
    assert len(story.list_tasks("test_writing")) == 1
    (story.folder / "released").touch()
    run_to_the_end(story, logins)

    check_refused_tests(story, 1, REFUSED, WRONG_REASON)
    assert story.list_stages()[2] == ("test_writing", 1, "passed")


def test_a_stopped_correction_goes_on_where_it_was(story, logins):
    """A stop undoes corrections, or loses the refused files not yet touched."""
    story.write_script(
        test_writing=[
            {"write": REFUSED},
            look_and_change(story, 1, CORRECTION, delete=TWO) | STILL_BUSY,
            look_and_change(story, 2),
        ]
    )
    stop_during(story, logins, "test_writing")
    run_to_the_end(story, logins)

    assert list_continued(story) == [("test_writing", 2)]
    assert "refused_tests" not in read_task(story, 2)
    assert read_seen_tests(story, 2) == {ONE: REFUSED[ONE]} | CORRECTION
    assert story.list_stages()[2] == ("test_writing", 1, "passed")
    assert list_locked(story) == {SHARED, ONE}


def test_after_four_interruptions_the_refused_files_come_back(story, logins):
    """After the owner's yes, the refused files are gone or half corrected."""
    half_done = [
        look_and_change(story, turn, {SHARED: "half = 1\n"}) | STILL_BUSY
        for turn in range(1, 5)
    ]
    last = look_and_change(story, 5, CORRECTION)
    story.write_script(test_writing=[{"write": REFUSED}, *half_done, last])
    for _ in half_done:
        stop_during(story, logins, "test_writing")
    run_to_the_end(story, logins)
    assert story.list_stages()[-1] == ("test_writing", 1, "blocked")

    story.answer(approved=True)
    run_to_the_end(story, logins)

    check_refused_tests(story, 5, REFUSED, WRONG_REASON)
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize("stops", [0, 1], ids=["at once", "after an interruption"])
def test_after_an_unusable_answer_the_refused_files_come_back(story, logins, stops):
    """The second try starts from nothing, or from what the first try changed."""
    half_done = look_and_change(story, 1, {SHARED: "half = 1\n"}) | STILL_BUSY
    turns = [{"write": REFUSED}, half_done][: 1 + stops]
    unusable = {"write": {LOOSE: "half = 1\n"}, "say": []}
    last = 2 + stops
    correct = look_and_change(story, last, CORRECTION)
    story.write_script(test_writing=[*turns, unusable, correct])
    for _ in range(stops):
        stop_during(story, logins, "test_writing")
    run_to_the_end(story, logins)

    check_refused_tests(story, last, REFUSED, WRONG_REASON)
    assert story.list_stages()[2] == ("test_writing", 1, "passed")


@pytest.mark.parametrize(
    "ending",
    [
        {"say": [], "sleep": 60},
        {"say": OVERSPENT, "sleep": 60},
        {"write": {"calculator.py": "sneaky = 1\n"}},
    ],
    ids=["time limit", "cost limit", "forbidden change"],
)
def test_after_a_rejected_run_the_refused_files_come_back(story, ending):
    """A rejected run's work is kept, or its empty list replaces the problems."""
    story.change_agent("test_writer", time_limit_seconds=8)
    own_work = CORRECTION | {LOOSE: PASSES_ALREADY}
    story.run(
        test_writing=[
            {"write": REFUSED},
            look_and_change(story, 1, own_work) | ending,
            look_and_change(story, 2, CORRECTION),
        ]
    )
    assert story.list_stages()[-1] == ("test_writing", 1, "waiting_on_owner")

    story.answer(approved=True)
    go_on(story)

    check_refused_tests(story, 2, REFUSED, WRONG_REASON)
    assert story.list_stages()[-1] == MERGED


def test_an_attempt_without_any_test_keeps_the_earlier_files(story):
    """An attempt that deleted every refused file leaves nothing to correct."""
    story.run(
        test_writing=[
            {"write": REFUSED},
            look_and_change(story, 1, delete=" ".join(REFUSED)),
            look_and_change(story, 2, CORRECTION),
        ]
    )
    assert story.list_stages()[-1] == ("test_writing", 1, "waiting_on_owner")

    story.answer(approved=True)
    go_on(story)

    check_refused_tests(story, 2, REFUSED, WRONG_REASON)
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize(
    "first",
    [{}, {"write": {LOOSE: PASSES_ALREADY, "calculator.py": "sneaky = 1\n"}}],
    ids=["no test", "forbidden change"],
)
def test_only_files_that_were_checked_are_given_back(story, first):
    """An attempt without checked tests counts as a refusal that kept files."""
    story.run(
        test_writing=[
            first,
            look_and_change(story, 1, REFUSED),
            look_and_change(story, 2, CORRECTION),
        ]
    )
    assert story.list_stages()[-1] == ("test_writing", 1, "waiting_on_owner")
    assert "refused_tests" not in read_task(story, 1)
    assert read_seen_tests(story, 1) == {}

    story.answer(approved=True)
    go_on(story)

    check_refused_tests(story, 2, REFUSED, WRONG_REASON)


@pytest.mark.parametrize("is_recorded", [False, True], ids=["before", "after"])
def test_a_stop_around_a_refusal_never_separates_list_and_files(
    story, monkeypatch, is_recorded
):
    """The files are stored too late, so a stop leaves only the list of problems."""
    record_result = ledger.record_result

    def stop_at_the_refusal(connection, job_id, result, run_id):
        if result.result != "failed":
            return record_result(connection, job_id, result, run_id)
        if is_recorded:
            record_result(connection, job_id, result, run_id)
        raise KeyboardInterrupt

    refuse_again = [look_and_change(story, turn, REFUSED) for turn in (1, 2)]
    with monkeypatch.context() as patched:
        patched.setattr(ledger, "record_result", stop_at_the_refusal)
        with pytest.raises(KeyboardInterrupt):
            story.run(test_writing=[{"write": REFUSED}, *refuse_again])
    go_on(story)

    tasks = [read_words(entry["task"]) for entry in story.list_tasks("test_writing")]
    told = [turn for turn, words in enumerate(tasks) if WRONG_REASON in words]
    assert told, "No test writer was told what is wrong"
    for turn in told:
        check_refused_tests(story, turn, REFUSED, WRONG_REASON)


def test_the_design_document_says_that_the_files_come_back():
    """The table of failures still describes a test writer that starts from nothing."""
    failure = "New tests pass before the build, or fail from an import or setup error"
    document = Path(__file__).parents[2] / "docs" / "v1.md"
    [row] = [
        line
        for line in document.read_text().splitlines()
        if line.startswith(f"| {failure} |")
    ]
    assert row.endswith(
        "Back to the test writer once, with the refused files and the list of "
        "problems. Then to me. |"
    )
