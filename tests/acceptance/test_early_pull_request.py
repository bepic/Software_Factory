"""GitHub tests a story's commit while the reviewer reads it.

Whole stories run here with stand-in agents and the stand-in for GitHub that
pull_requests.py explains. It finishes no test before the reviewer has started.
"""

import os
import time

import pytest
from interruptions import STILL_BUSY, run_to_the_end, stop_during
from project import ADD, say
from pull_requests import SHOWN_LOG, Github
from test_open_step import read_attempts
from test_step_line import read_line

from factory.runner import run_until_idle
from factory.workspace import run_git

GITHUB_FAILED_TOO = "GitHub's checks failed too. This is what they said:"
REASON = "The page names the wrong limit."
PROBLEMS = ["The weekly limit is called the 5 hour limit.", "The title is wrong."]
REJECTED = say("failed", REASON, PROBLEMS)
# Each build differs from the last one, so each has a commit of its own.
BUILDS = [
    {"write": {"calculator.py": f"# Take {number}.\n{ADD}"}} for number in (1, 2, 3)
]
STARTED = [("architecture_check", 0, "passed"), ("test_writing", 0, "passed")]


@pytest.fixture
def github(factory, monkeypatch):
    github = Github(factory)
    monkeypatch.setenv("PATH", f"{github.folder}:{os.environ['PATH']}")
    yield github
    github.release()


def list_last_stages(fix_round):
    """List the steps of a story from the build that gets it merged."""
    stages = ("building", "reviewing", "demo", "merging")
    last = [(stage, fix_round, "passed") for stage in stages]
    return [*last, ("architecture_record", 0, "passed")]


def go_on(factory):
    run_until_idle(factory.runner, factory.config)


def read_problems_for_lead(factory, turn):
    task = factory.list_tasks("building")[turn]["task"]
    return task["verdicts"][-1]["evidence"]["problems"]


def assert_both_lists(problems):
    assert problems[:-1] == PROBLEMS
    opening, found, text = problems[-1].partition(GITHUB_FAILED_TOO)
    assert (opening, found) == ("", GITHUB_FAILED_TOO)
    assert text.strip() == SHOWN_LOG


def test_a_passed_review_leaves_only_the_rest_of_the_wait(story, github):
    """GitHub starts after the review, or its late failure is overlooked."""
    github.set_rules(results=["failure"], late_looks=1)
    story.run(building=BUILDS)

    assert github.count_reviews("create") == [0]
    assert github.count_reviews("push") == [0, 1]
    assert story.list_stages() == [
        *STARTED,
        ("building", 0, "passed"),
        ("reviewing", 0, "passed"),
        ("demo", 0, "failed"),
        *list_last_stages(1),
    ]
    [text] = read_problems_for_lead(story, 1)
    assert text.strip() == SHOWN_LOG


@pytest.mark.parametrize(
    ("answer", "builds"),
    [("Fine", 1), ("Change before the review: say more", 2)],
    ids=["approved", "change"],
)
def test_nothing_is_opened_while_the_size_is_in_question(story, github, answer, builds):
    """Code that the owner may still refuse or change is already on GitHub."""
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(building=BUILDS)
    assert story.list_stages()[-1] == ("building", 0, "waiting_on_owner")
    assert github.list_events() == []

    story.answer(approved=True, reason=answer)
    go_on(story)

    assert github.count_reviews("create") == [0]
    assert len(github.list_commits()) == 1
    assert len(story.list_tasks("building")) == builds
    assert github.read_main() == github.list_commits()[0]
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_a_new_commit_goes_to_the_open_pull_request_and_is_tested_anew(story, github):
    """A second pull request is made, or the result of an older commit counts."""
    github.set_rules(results=["success", "failure", "success"], late_looks=1)
    story.run(building=BUILDS, reviewing=[REJECTED])

    assert github.count_reviews("create") == [0]
    assert github.count_reviews("push") == [0, 1, 2]
    assert story.list_stages() == [
        *STARTED,
        ("building", 0, "passed"),
        ("reviewing", 0, "failed"),
        ("building", 1, "passed"),
        ("reviewing", 1, "passed"),
        ("demo", 1, "failed"),
        *list_last_stages(2),
    ]
    assert github.read_main() == github.list_commits()[2]


def test_opening_is_tried_again_after_the_review(story, github):
    """A failed opening stops the review, or is never made up for."""
    github.set_rules(refuse_opening="before review")
    story.run()

    assert github.count_reviews("refused")[:1] == [0]
    assert github.count_reviews("create") == [1]
    assert story.list_stages() == [*STARTED, *list_last_stages(0)]


def test_a_second_failed_opening_blocks_with_the_known_words(story, github):
    """The story blocks before its review, or the reason has changed."""
    github.set_rules(refuse_opening="always")
    story.run()

    assert {0, 1} <= set(github.count_reviews("refused"))
    assert story.list_stages()[-2:] == [
        ("reviewing", 0, "passed"),
        ("demo", 0, "blocked"),
    ]
    reason = story.last_verdict()["reason"]
    assert reason.startswith("Opening the pull request failed: ")
    assert "GitHub is out of order" in reason


def test_the_lead_gets_the_mistakes_of_both_in_one_round(story, github):
    """GitHub's mistakes are lost or cost a second round, or the page hides them."""
    github.set_rules(results=["failure"], late_looks=1)
    story.run(building=BUILDS, reviewing=[REJECTED])

    assert story.list_stages() == [
        *STARTED,
        ("building", 0, "passed"),
        ("reviewing", 0, "failed"),
        *list_last_stages(1),
    ]
    assert_both_lists(read_problems_for_lead(story, 1))
    first_attempt = read_attempts(story, "reviewing")[0]
    assert "Sent back" in first_attempt
    shown = " ".join([REASON, *PROBLEMS, GITHUB_FAILED_TOO, *SHOWN_LOG.split()])
    assert shown in " ".join(first_attempt.split())


def test_the_last_round_ends_in_one_question_with_both_lists(story, github):
    """Without rounds left, the owner sees one list, or the line below has changed."""
    github.set_rules(results=["failure"] * 3)
    story.run(building=BUILDS, reviewing=[REJECTED] * 3)

    assert story.list_stages()[2:] == [
        ("building", 0, "passed"),
        ("reviewing", 0, "failed"),
        ("building", 1, "passed"),
        ("reviewing", 1, "failed"),
        ("building", 2, "passed"),
        ("reviewing", 2, "waiting_on_owner"),
    ]
    assert_both_lists(story.last_verdict()["evidence"]["problems"])
    line = read_line(story, "reviewing")
    assert "The reviewer found something to fix, but no fix rounds were left" in line


@pytest.mark.parametrize(
    ("rules", "first_event"),
    [
        ({"results": ["success"]}, "create"),
        ({"results": ["none"]}, "create"),
        ({"refuse_opening": "before review"}, "refused"),
    ],
    ids=["passed", "no result", "not opened"],
)
def test_without_a_failure_on_github_the_lead_gets_only_the_review(
    story, github, rules, first_event
):
    """A missing result blocks the story, or is told to the lead as a failure."""
    github.set_rules(**rules)
    story.run(building=BUILDS, reviewing=[REJECTED])

    assert github.count_reviews(first_event)[:1] == [0]
    assert read_problems_for_lead(story, 1) == PROBLEMS
    assert story.list_stages() == [
        *STARTED,
        ("building", 0, "passed"),
        ("reviewing", 0, "failed"),
        *list_last_stages(1),
    ]
    if first_event == "refused":
        # Nothing tests a commit without a pull request, so waiting is useless.
        assert github.list_commits()[0] not in github.list_commits("look")


@pytest.mark.parametrize(
    ("review", "state"),
    [(say("ask_owner", "Which limit?"), "waiting_on_owner"), ({"say": []}, "blocked")],
    ids=["asks", "can't finish"],
)
def test_a_review_without_a_verdict_does_not_wait_for_github(
    story, github, review, state
):
    """The owner's question is held back until GitHub is finished."""
    github.set_rules(results=["never"])
    story.change_command("time_limit_seconds", 25)
    review = review | {"shell": "touch ../../review-ended"}
    story.run(reviewing=[review, review])
    waited = time.time() - (story.folder / "review-ended").stat().st_mtime

    assert github.count_reviews("create") == [0]
    assert story.list_stages()[-1] == ("reviewing", 0, state)
    assert waited < 20


@pytest.mark.usefixtures("story_id")
def test_only_the_commit_that_passed_both_is_tried_and_merged(factory, github):
    """The owner tries a commit that GitHub refused, or it merges without a yes."""
    before = github.read_main()
    github.set_rules(results=["failure", "success"])
    factory.run(building=BUILDS)

    assert github.count_reviews("create") == [0]
    waiting = [stage for stage in factory.list_stages() if "waiting" in stage[2]]
    assert waiting == [("demo", 1, "waiting_on_owner")]
    assert github.read_main() == before

    factory.answer(approved=True)
    go_on(factory)

    assert github.read_main() == github.list_commits()[1]


@pytest.mark.usefixtures("story_id")
def test_nothing_is_merged_if_something_was_pushed_later(factory, github):
    """A commit that nobody reviewed is merged with the owner's yes."""
    before = github.read_main()
    factory.run()
    assert github.count_reviews("create") == [0]
    commit = github.list_commits()[0]
    later = run_git(
        factory.repository,
        *("commit-tree", f"{commit}^{{tree}}", "-p", commit, "-m", "Later"),
    ).strip()
    branch = f"refs/heads/story-{factory.list_jobs()[0]['story_id']}"
    run_git(factory.repository, "push", "--quiet", "origin", f"{later}:{branch}")

    factory.answer(approved=True)
    go_on(factory)

    assert factory.list_stages()[-1] == ("merging", 0, "blocked")
    assert github.read_main() == before


@pytest.mark.parametrize(
    ("moment", "reviews"),
    [("create", []), ("review", [STILL_BUSY]), ("look", [REJECTED])],
    ids=["opening", "reviewing", "waiting for GitHub"],
)
def test_a_stopped_review_goes_on_with_the_same_pull_request(
    story, github, logins, moment, reviews
):
    """A stop costs a fix round, or leads to another commit or pull request."""
    story.write_script(reviewing=reviews)
    if moment == "review":
        stop_during(story, logins, "reviewing")
    else:
        github.stop_factory_at(moment, logins)
    assert github.count_reviews("create") == [0]
    assert story.list_stages()[-1] == ("reviewing", 0, "claimed")

    run_to_the_end(story, logins)

    assert story.list_stages() == [*STARTED, *list_last_stages(0)]
    assert len(github.list_commits("create")) == 1
    assert len(github.list_commits()) == 1


def test_a_stop_after_the_review_does_not_repeat_it(story, github, logins):
    """A stop while the rest of GitHub's tests run costs a second review."""
    story.write_script()
    github.stop_factory_at("look", logins)
    assert github.count_reviews("create") == [0]
    assert story.list_stages()[-1] == ("demo", 0, "claimed")

    run_to_the_end(story, logins)

    assert story.list_stages() == [*STARTED, *list_last_stages(0)]
    assert len(story.list_tasks("reviewing")) == 1
