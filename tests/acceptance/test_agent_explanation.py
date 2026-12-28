"""A passed step keeps what its agent said, after the factory's own result.

Real stories run here with stand-in agents, and the tests read the opened step on
the status page as text. The label that says whose explanation it is stands between
the factory's result and the explanation, and names "test writer" or "lead".
"""

import json
import re

import pytest
from project import ADD, WRITE_CODE, WRITE_TEST, say
from test_open_step import do_next, read_attempts, read_only_attempt
from test_story_path import add_story

from factory.ledger import NextJob
from factory.runner import run_until_idle

TESTS_RESULT = "The new tests fail because the behavior is missing"
BUILD_RESULT = "All tests, the linter and the format check pass"
LARGE_CHANGE_RESULT = (
    r"The change is \d+ lines\. Approve to keep it as one story, "
    r"or decline to end the story here and split it\."
)
ABOUT_TESTS = "I check one small sum, since a user would try that first."
ABOUT_BUILD = "I kept the sum in one function, as nothing else needs it."
ABOUT_SECOND_BUILD = "I added a comment that names the sum."
ABOUT_THIRD_BUILD = "I put the right sum back."
LONG_EXPLANATION = "\n\n".join(
    f"Point {number}: the sum holds when first < second & both are whole."
    for number in range(1, 101)
)


def explain(action, explanation):
    return action | say("passed", explanation)


def write_calculator(text):
    return {"write": {"calculator.py": text}}


def assert_explained(attempt, result, author, explanation):
    """Check for the factory's result, a label with the author, the explanation."""
    shown_explanation = " ".join(explanation.split())
    assert shown_explanation in attempt, f"No explanation in: {attempt}"
    before, _ = attempt.split(shown_explanation, 1)
    found = re.search(rf"{result}(.*)", before)
    assert found, f"The factory's result does not come first in: {attempt}"
    label = found[1].lower()
    authors = [name for name in ("test writer", "lead") if name in label]
    assert authors == [author], f"The label is: {label!r}"


@pytest.mark.parametrize(
    ("stage", "action", "result", "author"),
    [
        ("test_writing", WRITE_TEST, TESTS_RESULT, "test writer"),
        ("building", WRITE_CODE, BUILD_RESULT, "lead"),
    ],
)
def test_a_passed_attempt_shows_the_full_explanation_after_the_result(
    story, stage, action, result, author
):
    story.run(**{stage: [explain(action, LONG_EXPLANATION)]})

    attempt = read_only_attempt(story, stage)
    assert "Passed" in attempt
    assert_explained(attempt, result, author, LONG_EXPLANATION)


@pytest.mark.parametrize(
    ("approved", "answer"), [(True, "You approved"), (False, "You declined")]
)
def test_a_build_that_asks_about_its_size_shows_the_explanation(
    story, approved, answer
):
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(building=[explain(WRITE_CODE, LONG_EXPLANATION)])

    waiting = read_only_attempt(story, "building")
    assert "Asked you" in waiting
    assert_explained(waiting, LARGE_CHANGE_RESULT, "lead", LONG_EXPLANATION)

    story.answer(approved, reason="Fine by me")
    answered = read_only_attempt(story, "building")
    assert re.search(f"{answer}.*Fine by me", answered), answered
    assert_explained(answered, LARGE_CHANGE_RESULT, "lead", LONG_EXPLANATION)


def test_each_passed_attempt_shows_its_own_explanation(story):
    wrong_sum = write_calculator("def add(first, second):\n    return 0\n")
    right_sum = write_calculator("# Adds.\n" + ADD)
    story.run(
        building=[
            explain(WRITE_CODE, ABOUT_BUILD),
            explain(wrong_sum, ABOUT_SECOND_BUILD),
            explain(right_sum, ABOUT_THIRD_BUILD),
        ],
        reviewing=[say("failed", "Unclear", ["Say what it does"])],
    )

    first, second, third = read_attempts(story, "building")
    assert "Sent back" in second
    assert_explained(first, BUILD_RESULT, "lead", ABOUT_BUILD)
    assert_explained(third, BUILD_RESULT, "lead", ABOUT_THIRD_BUILD)
    for other in (ABOUT_SECOND_BUILD, ABOUT_THIRD_BUILD):
        assert other not in first
    for other in (ABOUT_BUILD, ABOUT_SECOND_BUILD):
        assert other not in third


def test_attempts_from_before_look_the_same_next_to_explained_ones(factory):
    add_story(factory, "Old story")
    do_next(factory, "passed", next_job=NextJob("test_writing", 0))
    do_next(factory, "passed", TESTS_RESULT, next_job=NextJob("building", 0))
    asked = "The change is 400 lines"
    do_next(factory, "waiting_on_owner", asked, stage_if_approved="reviewing")
    add_story(factory, "New story")
    factory.run(
        test_writing=[explain(WRITE_TEST, ABOUT_TESTS)],
        building=[explain(WRITE_CODE, ABOUT_BUILD)],
    )

    [new_tests] = read_attempts(factory, "test_writing", "New story")
    [new_build] = read_attempts(factory, "building", "New story")
    assert_explained(new_tests, TESTS_RESULT, "test writer", ABOUT_TESTS)
    assert_explained(new_build, BUILD_RESULT, "lead", ABOUT_BUILD)

    time, cost = r"· \d+ s", "No cost recorded"
    [old_tests] = read_attempts(factory, "test_writing", "Old story")
    [old_build] = read_attempts(factory, "building", "Old story")
    assert re.fullmatch(rf": Passed {time} {TESTS_RESULT} {cost}", old_tests.strip())
    assert re.fullmatch(rf": Asked you {time} {asked} {cost}", old_build.strip())


def test_the_explanations_are_not_passed_on_to_later_agents(story):
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(
        test_writing=[explain(WRITE_TEST, ABOUT_TESTS)],
        building=[
            explain(WRITE_CODE, ABOUT_BUILD),
            explain(write_calculator("# Adds.\n" + ADD), ABOUT_SECOND_BUILD),
        ],
        reviewing=[say("failed", "Unclear", ["Say what it does"])],
    )
    story.answer(approved=True)
    run_until_idle(story.runner, story.config)

    [tests] = read_attempts(story, "test_writing")
    asked, passed = read_attempts(story, "building")
    assert ABOUT_TESTS in tests
    assert ABOUT_BUILD in asked
    assert ABOUT_SECOND_BUILD in passed

    later_tasks = {
        stage: story.list_tasks(stage)
        for stage in ("building", "reviewing", "architecture_record")
    }
    assert [len(tasks) for tasks in later_tasks.values()] == [2, 2, 1]
    received = json.dumps(later_tasks)
    for explanation in (ABOUT_TESTS, ABOUT_BUILD, ABOUT_SECOND_BUILD):
        assert explanation not in received
