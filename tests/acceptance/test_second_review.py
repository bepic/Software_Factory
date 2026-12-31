"""In a later review, the reviewer gets its earlier problems and what changed since.

Real stories run here with stand-in agents. Each build has a line of its own, "Take"
and its number, so a test can tell from which build a change comes.
"""

import pytest
from interruptions import STILL_BUSY, read_words, run_to_the_end, stop_during
from project import ADD, NEW_TEST, say
from test_story_path import add_story

from factory.runner import run_until_idle

BUILDS = [
    {"write": {"calculator.py": f"# Take {number}.\n{ADD}"}} for number in range(1, 6)
]
# The second one quotes the factory's words, as a review of the factory itself may.
PROBLEMS = [
    ["The title is wrong.", "The sum is unclear."],
    ['The page hides "GitHub\'s checks failed too. This is what they said:".'],
    ["The name is too long."],
]
REJECTED = [say("failed", "Not yet", problems) for problems in PROBLEMS]
REMARK = "The colour could be warmer."
UNUSABLE = {"say": []}


def go_on(factory):
    run_until_idle(factory.runner, factory.config)


def list_reviews(factory):
    return [entry["task"] for entry in factory.list_tasks("reviewing")]


def list_problems(factory):
    """List the earlier problems that each review was given, None without the field."""
    fields = [task.get("since_last_review") for task in list_reviews(factory)]
    return [field and field["your_problems"] for field in fields]


def list_lines(diff, sign):
    """Return the lines that a diff adds or removes, without the names of files."""
    return {
        line[1:]
        for line in diff.splitlines()
        if line.startswith(sign) and not line.startswith(sign * 3) and line[1:]
    }


def assert_changed(task, added, removed):
    """Check what a review was told is new, and that it still got everything."""
    changes = task["since_last_review"]["changes"]
    assert (list_lines(changes, "+"), list_lines(changes, "-")) == (added, removed)
    whole = {line for line in (ADD + NEW_TEST).splitlines() if line}
    assert whole | added <= list_lines(task["diff"], "+")


def test_each_later_review_gets_its_newest_problems_and_the_changes(story):
    """Problems are old, missing after the last round, or mixed with GitHub's."""
    check = story.config.commands.check_pull_request
    failing = ["sh", "-c", "echo one sum is wrong; exit 1"]
    story.change_command("check_pull_request", failing)
    story.run(building=BUILDS, reviewing=REJECTED)
    assert story.list_stages()[-1] == ("reviewing", 2, "waiting_on_owner")
    story.change_command("check_pull_request", check)
    story.answer(approved=True)
    go_on(story)

    assert list_problems(story) == [None, *PROBLEMS]
    for number, task in enumerate(list_reviews(story)[1:], 1):
        assert_changed(task, {f"# Take {number + 1}."}, {f"# Take {number}."})


def test_the_changes_of_every_build_since_the_review_are_there(story):
    """Only the last build is shown, and not the refused one before it."""
    refused = {"write": {"calculator.py": "", "extra.py": "EXTRA = 1\n"}}
    story.run(building=[BUILDS[0], refused, BUILDS[1]], reviewing=REJECTED[:1])

    assert ("building", 1, "failed") in story.list_stages()
    assert list_problems(story) == [None, PROBLEMS[0]]
    added = {"# Take 2.", "EXTRA = 1"}
    assert_changed(list_reviews(story)[1], added, {"# Take 1."})


@pytest.mark.parametrize("came_back", ["GitHub", "demo"])
def test_after_a_passed_review_there_are_changes_but_no_problems(factory, came_back):
    """Solved problems or notes of a passed review come back, or the field is gone."""
    add_story(factory)
    if came_back == "GitHub":
        fail_once = 'if git grep -q "Take 2" "$0"; then echo wrong; exit 1; fi'
        command = ["sh", "-c", fail_once, "{branch}"]
        factory.change_command("check_pull_request", command)
    passed = say("passed", "Fine", [REMARK])
    factory.run(building=BUILDS, reviewing=[REJECTED[0], passed])
    if came_back == "demo":
        factory.answer(approved=False, reason="Wrong place")
        go_on(factory)

    assert len(factory.list_tasks("building")) == 3
    assert list_problems(factory) == [None, PROBLEMS[0], []]
    last = list_reviews(factory)[2]
    assert_changed(last, {"# Take 3."}, {"# Take 2."})
    assert REMARK not in read_words(last)


@pytest.mark.parametrize("trouble", ["interrupted", "blocked"])
def test_a_review_without_a_result_is_not_the_last_one(story, logins, trouble):
    """An unfinished review, or the yes after it, counts as an earlier review."""
    if trouble == "interrupted":
        story.write_script(building=BUILDS, reviewing=[REJECTED[0], STILL_BUSY])
        stop_during(story, logins, "reviewing")
        run_to_the_end(story, logins)
    else:
        story.run(building=BUILDS, reviewing=[REJECTED[0], UNUSABLE, UNUSABLE])
        assert story.list_stages()[-1] == ("reviewing", 1, "blocked")
        story.answer(approved=True)
        go_on(story)

    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")
    assert list_problems(story)[-1] == PROBLEMS[0]
    assert_changed(list_reviews(story)[-1], {"# Take 2."}, {"# Take 1."})


def test_a_second_look_at_the_same_commit_has_nothing_new(story):
    """The reviewer is told of changes when only its question was answered."""
    question = say("ask_owner", "Which sum?")
    story.run(building=BUILDS, reviewing=[question, REJECTED[0]])
    story.answer(approved=True)
    go_on(story)

    assert list_problems(story) == [None, None, PROBLEMS[0]]


def test_the_handover_of_a_change_is_not_a_review(story):
    """The first review is told that it had reviewed the story before."""
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(building=BUILDS, reviewing=REJECTED[:1])
    assert story.list_stages()[-1] == ("building", 0, "waiting_on_owner")
    story.answer(approved=True, reason="Change before the review: say more")
    go_on(story)

    assert list_problems(story) == [None, PROBLEMS[0]]
    assert_changed(list_reviews(story)[1], {"# Take 3."}, {"# Take 2."})
