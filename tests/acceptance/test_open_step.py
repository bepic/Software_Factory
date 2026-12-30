"""A step of a story on the status page can be opened to read what happened.

These tests read the saved page as a browser with scripts turned off would. So a
step that can be opened is a <details> element, with the step's name and state in
its <summary>. They read the opened part as text, by these rules:

- Each attempt starts with the word "Attempt" and its number.
- A length of time has units, such as "3 min", "3m 5s" or "1 h 5 min".
- An amount of money follows its label, which names "Claude plan" or "Copilot".
"""

import re
from decimal import Decimal

import psycopg
import pytest
from test_story_path import (
    STEPS,
    PageParser,
    add_story,
    bring_into_state,
    move_to,
    read_state,
)

from factory import ledger
from factory.ledger import NextJob, Result, Usage
from factory.status_page import write_status_page

ENDINGS = {
    "passed": "Passed",
    "failed": "Sent back",
    "waiting_on_owner": "Asked you",
    "blocked": "Could not continue",
}
MINUTE = 60
HOUR = 60 * MINUTE
SECONDS_IN = {"h": HOUR, "m": MINUTE, "s": 1}
LENGTH_OF_TIME = re.compile(
    r"(\d+(?:\.\d+)?)\s*"
    r"(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])"
)
LABELLED_AMOUNT = re.compile(
    r"(Claude plan|Copilot)(?:(?!Claude plan|Copilot)[^$])*\$(\d+\.\d+)"
)
INLINE_TAGS = {"span", "a", "b", "i", "em", "strong", "small", "code", "label"}


class AttributeParser(PageParser):
    """Also keeps the attributes of each element."""

    def handle_starttag(self, tag, attrs):
        parent = self.open_elements[-1]
        super().handle_starttag(tag, attrs)
        parent.children[-1].attributes = dict(attrs)


def read_elements(factory):
    write_status_page(factory.runner, factory.config.status_page)
    parser = AttributeParser()
    parser.feed(factory.config.status_page.read_text())
    return parser.open_elements[0].list_elements()[1:]


def list_child_elements(element):
    return [child for child in element.children if not isinstance(child, str)]


def find_rows(factory, story_name="Add numbers"):
    """Return the row of each step of a story, by the step's name."""
    heading = ""
    for element in read_elements(factory):
        if element.tag in ("h2", "h3"):
            heading = element.read_text()
        if story_name in heading and element.is_path():
            rows = list_child_elements(element)
            return {
                name: next(
                    row for row in rows if re.search(rf"\b{name}\b", row.read_text())
                )
                for name in STEPS.values()
            }
    raise AssertionError(f'"{story_name}" does not show its steps')


def find_openers(row):
    return [element for element in row.list_elements() if element.tag == "details"]


def read_opened(row):
    """Return the text a step shows only when it is open."""
    openers = find_openers(row)
    assert len(openers) == 1, f"This step cannot be opened: {row.read_text()}"
    return " ".join(
        child.read_text()
        for child in list_child_elements(openers[0])
        if child.tag != "summary"
    )


def read_attempts(factory, stage, story_name="Add numbers"):
    """Return the text of each attempt in an opened step, in the page's order."""
    opened = read_opened(find_rows(factory, story_name)[STEPS[stage]])
    _, *parts = re.split(r"\bAttempt (\d+)\b", opened)
    numbers, attempts = parts[::2], parts[1::2]
    assert attempts, f"No numbered attempt in: {opened}"
    assert numbers == [str(number + 1) for number in range(len(attempts))]
    return attempts


def read_only_attempt(factory, stage):
    attempts = read_attempts(factory, stage)
    assert len(attempts) == 1
    return attempts[0]


def list_endings(attempt):
    return [ending for ending in ENDINGS.values() if ending in attempt]


def read_seconds(attempt):
    lengths = LENGTH_OF_TIME.findall(attempt)
    assert lengths, f"No length of time in: {attempt}"
    return sum(float(number) * SECONDS_IN[unit[0]] for number, unit in lengths)


def read_amounts(attempt):
    return {
        label: Decimal(amount) for label, amount in LABELLED_AMOUNT.findall(attempt)
    }


def claim(factory):
    return ledger.claim_job(factory.runner, "test runner")


def finish(factory, job_id, result, reason="Because", problems=(), **what_follows):
    evidence = {"problems": list(problems)} if problems else {}
    outcome = Result(result, reason, evidence=evidence, **what_follows)
    ledger.record_result(factory.runner, job_id, outcome, run_id=None)


def do_next(factory, result, reason="Because", problems=(), **what_follows):
    finish(factory, claim(factory), result, reason, problems, **what_follows)


def start_run(factory, story_id, job_id, billing="subscription", **cost):
    """Start an agent on a build and record what it has cost so far."""
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.runner, "agent", "lead"),
        subject_id=story_id,
        stage="building",
        tool="stand-in",
        model="none",
        billing=billing,
        job_id=job_id,
    )
    if cost:
        amounts = {name: Decimal(amount) for name, amount in cost.items()}
        ledger.record_usage(factory.runner, run_id, Usage(**amounts))
    return run_id


@pytest.fixture
def let_time_pass(test_ledger):
    """Move everything recorded about jobs into the past, as if time went by."""
    moments = {
        "job": ["created_at", "claimed_at"],
        "job_event": ["happened_at"],
        "verdict": ["recorded_at"],
        "run": ["started_at", "finished_at"],
    }

    def move_back(seconds):
        with psycopg.connect(test_ledger.admin_address) as admin:
            # History refuses changes, and only a test may pretend to be older.
            admin.execute("set session_replication_role = replica")
            for table, columns in moments.items():
                changes = ", ".join(
                    f"{column} = {column} - make_interval(secs => {seconds})"
                    for column in columns
                )
                admin.execute(f"update factory.{table} set {changes}")

    return move_back


def read_style(elements, wanted):
    """Collect the declarations of every style rule that names an element."""
    sheet = " ".join(
        " ".join(element.children) for element in elements if element.tag == "style"
    )
    names = {wanted.tag}
    names |= {f".{name}" for name in wanted.attributes.get("class", "").split()}
    found = [wanted.attributes.get("style", "")]
    for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", sheet):
        targets = [selector.split()[-1:] for selector in selectors.split(",")]
        if any(
            target and set(re.findall(r"\.?[\w-]+", target[0])) <= names
            for target in targets
        ):
            found.append(declarations)
    return re.sub(r"\s+", "", ";".join(found))


def test_the_steps_of_every_story_are_listed_one_per_row(factory):
    add_story(factory, "Ended story")
    do_next(factory, "waiting_on_owner", stage_if_approved="architecture_check")
    factory.answer(approved=False)
    # The queued story comes last, because the oldest queued job is claimed first.
    for state in ("waiting on you", "blocked", "running", "queued"):
        add_story(factory, f"Story {state}")
        bring_into_state(factory, "architecture_check", state)

    elements = read_elements(factory)
    # The first list is in the card "Factory health", which has tests of its own.
    fold, *paths = [element for element in elements if element.is_path()]
    assert "no trouble" in fold.read_text()
    assert len(paths) == 5
    for path in paths:
        rows = list_child_elements(path)
        steps_in_rows = [
            [
                name
                for name in STEPS.values()
                if re.search(rf"\b{name}\b", row.read_text())
            ]
            for row in rows
        ]
        assert steps_in_rows == [[name] for name in STEPS.values()]
        style = read_style(elements, path)
        side_by_side = "display:flex" in style and "flex-direction:column" not in style
        assert not side_by_side, "The steps wrap across the card"
        assert "grid-template-columns" not in style
        for row in rows:
            assert row.tag not in INLINE_TAGS
            assert not re.search(r"display:inline|float:", read_style(elements, row))


def test_only_steps_with_a_finished_attempt_can_be_opened(factory):
    add_story(factory)
    move_to(factory, "building")
    claim(factory)

    rows = find_rows(factory)
    openable = [name for name, row in rows.items() if find_openers(row)]
    assert openable == ["Check against decisions", "Write tests"]
    for name in openable:
        [opener] = find_openers(rows[name])
        summary = list_child_elements(opener)[0]
        assert summary.tag == "summary"
        assert name in summary.read_text()
        assert read_state(summary.read_text()) == "done"
        assert "Because" in read_opened(rows[name])
        assert "Because" not in summary.read_text()
    assert read_state(rows["Build"].read_text()) == "running"
    for name in list(STEPS.values())[3:]:
        assert read_state(rows[name].read_text()) == "still to come"


def test_all_steps_are_closed_when_the_page_loads(factory):
    add_story(factory)
    move_to(factory, "reviewing")
    do_next(factory, "failed", next_job=NextJob("building", 1))

    openers = [
        opener for row in find_rows(factory).values() for opener in find_openers(row)
    ]
    assert len(openers) == 4
    assert not [opener for opener in openers if "open" in opener.attributes]


def test_steps_can_be_opened_for_stories_in_every_section(factory):
    def add_with_attempt(name, result, **what_follows):
        story_id = add_story(factory, name)
        do_next(factory, result, f"Reason of {name}", **what_follows)
        return story_id

    again = {"stage_if_approved": "architecture_check"}
    add_with_attempt("Ended story", "waiting_on_owner", **again)
    factory.answer(approved=False)
    add_with_attempt("Waiting story", "waiting_on_owner", **again)
    add_with_attempt("Blocked story", "blocked", **again)
    to_tests = {"next_job": NextJob("test_writing", 0)}
    add_with_attempt("Running story", "passed", **to_tests)
    claim(factory)
    moved_id = add_with_attempt("Moved story", "passed", **to_tests)
    mismatch = {"story_id": moved_id, "detail": "The branch has moved"}
    ledger.record_drift(factory.runner, [mismatch])
    add_with_attempt("Queued story", "passed", **to_tests)

    for state in ("Ended", "Waiting", "Blocked", "Running", "Moved", "Queued"):
        attempts = read_attempts(factory, "architecture_check", f"{state} story")
        assert len(attempts) == 1
        assert f"Reason of {state} story" in attempts[0]


def test_an_opened_step_lists_the_attempts_from_before_it_was_sent_back(factory):
    add_story(factory)
    move_to(factory, "building")
    do_next(factory, "passed", "First build", next_job=NextJob("reviewing", 0))
    do_next(factory, "failed", "First review", next_job=NextJob("building", 1))
    do_next(factory, "passed", "Second build", next_job=NextJob("reviewing", 1))
    do_next(factory, "passed", "Second review", next_job=NextJob("demo", 1))
    do_next(
        factory,
        "waiting_on_owner",
        "First demo",
        stage_if_approved="merging",
        stage_if_declined="building",
    )
    factory.answer(approved=False, reason="Wrong color")
    do_next(factory, "failed", "Third build", next_job=NextJob("building", 1))

    expected = {
        "building": ["First build", "Second build", "Third build"],
        "reviewing": ["First review", "Second review"],
        "demo": ["First demo"],
    }
    for stage, reasons in expected.items():
        attempts = read_attempts(factory, stage)
        assert len(attempts) == len(reasons)
        for attempt, reason in zip(attempts, reasons, strict=True):
            assert reason in attempt

    review = find_rows(factory)["Review"]
    [opener] = find_openers(review)
    summary = list_child_elements(opener)[0]
    assert read_state(summary.read_text()) == "still to come"


def test_an_attempt_in_a_fix_round_shows_the_number_of_the_round(factory):
    add_story(factory)
    move_to(factory, "building")
    do_next(factory, "failed", next_job=NextJob("building", 1))
    do_next(factory, "failed", next_job=NextJob("building", 2))
    do_next(factory, "passed", next_job=NextJob("reviewing", 2))
    do_next(factory, "passed", next_job=NextJob("demo", 2))

    def list_rounds(stage):
        return [
            re.findall(r"\bround (\d+)\b", attempt, re.IGNORECASE)
            for attempt in read_attempts(factory, stage)
        ]

    assert list_rounds("building") == [[], ["1"], ["2"]]
    assert list_rounds("reviewing") == [["2"]]


@pytest.mark.parametrize(
    ("result", "what_follows"),
    [
        ("passed", {"next_job": NextJob("reviewing", 0)}),
        ("failed", {"next_job": NextJob("building", 1)}),
        ("waiting_on_owner", {"stage_if_approved": "building"}),
        ("blocked", {"stage_if_approved": "building"}),
    ],
)
def test_an_attempt_says_how_it_ended_and_why(factory, result, what_follows):
    add_story(factory)
    move_to(factory, "building")
    problems = ["The sum is wrong", "The name is unclear"]
    do_next(factory, result, "The numbers differ", problems, **what_follows)

    attempt = read_only_attempt(factory, "building")
    assert list_endings(attempt) == [ENDINGS[result]]
    in_order = [ENDINGS[result], "The numbers differ", *problems]
    assert re.search(".*".join(in_order), attempt), attempt
    assert "You approved" not in attempt
    assert "You declined" not in attempt


@pytest.mark.parametrize("result", ["waiting_on_owner", "blocked"])
@pytest.mark.parametrize(
    ("approved", "answer", "other_answer"),
    [
        (True, "You approved", "You declined"),
        (False, "You declined", "You approved"),
    ],
)
def test_an_answered_attempt_also_shows_the_answer(
    factory, result, approved, answer, other_answer
):
    add_story(factory)
    move_to(factory, "building")
    do_next(factory, result, "A choice is needed", stage_if_approved="building")
    factory.answer(approved, reason="Blue suits it best")

    attempt = read_only_attempt(factory, "building")
    assert list_endings(attempt) == [ENDINGS[result]]
    assert "A choice is needed" in attempt
    assert re.search(f"{answer}.*Blue suits it best", attempt), attempt
    assert other_answer not in attempt


def test_the_time_of_an_attempt_leaves_out_all_waiting(factory, let_time_pass):
    add_story(factory)
    move_to(factory, "building")
    let_time_pass(5 * HOUR)
    job_id = claim(factory)
    let_time_pass(3 * MINUTE)
    finish(factory, job_id, "waiting_on_owner", stage_if_approved="building")
    let_time_pass(2 * HOUR)

    # The page may round to whole minutes.
    about_three_minutes = pytest.approx(3 * MINUTE, abs=MINUTE)
    assert read_seconds(read_only_attempt(factory, "building")) == about_three_minutes
    factory.answer(approved=True)
    assert read_seconds(read_only_attempt(factory, "building")) == about_three_minutes


def test_an_interrupted_attempt_counts_from_its_first_start(factory, let_time_pass):
    story_id = add_story(factory)
    move_to(factory, "building")
    start_run(factory, story_id, claim(factory), estimated_cost_usd="0.30")
    let_time_pass(10 * MINUTE)
    ledger.requeue_interrupted_jobs(factory.runner, "test runner")
    job_id = claim(factory)
    run_id = start_run(factory, story_id, job_id, estimated_cost_usd="0.12")
    let_time_pass(5 * MINUTE)
    ledger.finish_run(factory.runner, run_id, "succeeded")
    finish(factory, job_id, "passed", next_job=NextJob("reviewing", 0))

    attempt = read_only_attempt(factory, "building")
    assert read_seconds(attempt) == pytest.approx(15 * MINUTE, abs=MINUTE)
    assert read_amounts(attempt)["Claude plan"] == Decimal("0.42")


def test_an_attempt_shows_both_kinds_of_cost_of_all_its_runs(factory):
    story_id = add_story(factory)
    move_to(factory, "building")

    def spend(job_id, outcome, billing, **cost):
        run_id = start_run(factory, story_id, job_id, billing, **cost)
        ledger.finish_run(factory.runner, run_id, outcome)

    first_id = claim(factory)
    spend(first_id, "failed", "subscription", estimated_cost_usd="0.10")
    spend(first_id, "killed", "subscription", estimated_cost_usd="0.20")
    spend(first_id, "succeeded", "subscription", estimated_cost_usd="0.12")
    spend(first_id, "killed", "token_billed", charged_cost_usd="0.05")
    spend(first_id, "succeeded", "token_billed", charged_cost_usd="0.11")
    finish(factory, first_id, "failed", next_job=NextJob("building", 1))
    second_id = claim(factory)
    spend(second_id, "succeeded", "subscription", estimated_cost_usd="0.75")
    finish(factory, second_id, "failed", next_job=NextJob("building", 2))
    third_id = claim(factory)
    spend(third_id, "succeeded", "token_billed", charged_cost_usd="0.64")
    finish(factory, third_id, "passed", next_job=NextJob("reviewing", 2))

    first, second, third = read_attempts(factory, "building")
    both = {"Claude plan": Decimal("0.42"), "Copilot": Decimal("0.16")}
    assert read_amounts(first) == both
    assert read_amounts(second)["Claude plan"] == Decimal("0.75")
    assert read_amounts(third)["Copilot"] == Decimal("0.64")
    for attempt in (first, second, third):
        assert "No cost recorded" not in attempt


def test_an_attempt_without_a_cost_says_so(factory):
    story_id = add_story(factory)
    move_to(factory, "building")
    do_next(factory, "failed", "No agent ran", next_job=NextJob("building", 1))
    job_id = claim(factory)
    ledger.finish_run(factory.runner, start_run(factory, story_id, job_id), "failed")
    finish(factory, job_id, "failed", next_job=NextJob("building", 2))

    attempts = read_attempts(factory, "building")
    assert len(attempts) == 2
    for attempt in attempts:
        assert "No cost recorded" in attempt
        assert "$" not in attempt


def test_a_saved_copy_needs_no_other_file_to_open_a_step(factory):
    add_story(factory)
    reason = 'Shown as <img src="https://example.com/a.png">'
    do_next(factory, "passed", reason, next_job=NextJob("test_writing", 0))

    assert reason in read_only_attempt(factory, "architecture_check")
    elements = read_elements(factory)
    loading_tags = {"link", "img", "iframe", "object", "embed"}
    assert not loading_tags & {element.tag for element in elements}
    assert not [element for element in elements if "src" in element.attributes]
    for element in elements:
        if element.tag == "style":
            assert not re.search(r"@import|url\(", " ".join(element.children))
        if element.tag == "script":
            assert not re.search(
                r"\bfetch\b|XMLHttpRequest|\bimport\b|EventSource|WebSocket",
                " ".join(element.children),
            )


def test_the_page_reloads_by_a_script_that_looks_for_open_steps(factory):
    """No browser runs here, so this only checks what the script mentions."""
    add_story(factory)
    elements = read_elements(factory)

    timers = [
        element
        for element in elements
        if element.attributes.get("http-equiv", "").lower() == "refresh"
    ]
    assert not timers, "The page still has a fixed refresh timer"
    scripts = [element for element in elements if element.tag == "script"]
    assert len(scripts) == 1
    script = " ".join(scripts[0].children)
    assert "reload" in script
    assert re.search(r"\b(30_?000|30e3|30\s*\*\s*1_?000)\b", script)
    assert re.search(r"\bopen\b", script)
