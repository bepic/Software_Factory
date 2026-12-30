"""At a Claude limit the factory keeps the work, says until when it waits, and stops.

The factory runs as its own process, with its real translator for Claude Code. Only
Claude Code itself is played, as claude_limits.py explains.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from claude_limits import (
    ANSWER,
    DAY,
    HOUR,
    NO_ANSWER,
    TOKENS,
    ask_for_work,
    find_reset,
    list_times_in_half_an_hour,
    list_waits,
    show_time,
    stop_at_limit,
    tell_limit,
    use_claude,
)
from interruptions import list_continued, read_task, run_to_the_end, wait_until
from project import WRITE_CODE
from shown_page import ShownPage
from styled_page import StyledPage
from test_check_work import read_ledger
from test_interrupted_step import GIVE_UP, HELPER, JUNK, MERGED
from test_open_step import read_only_attempt
from test_step_line import load_source
from test_story_path import add_story

from factory.workspace import run_git

FIRST_STEP = "architecture_check"
HEADING = "What we are building and why"
SENTENCE = "Nothing is running. 1 story is queued. Nothing waits for you."
# The architect also does the last step of a story.
LAST_STEP = {"architecture_record": [{"say": [ANSWER]}]}
NESTED = {"five_hour": {"utilization": 1, "status": "rejected"}}


def test_a_limited_build_goes_on_with_its_files(story, logins, monkeypatch):
    """A limit uses a second try or a fix round, or loses the unfinished files."""
    use_claude(story, monkeypatch, "lead")
    wrong = {"write": {"calculator.py": "def add(a, b):\n    return 7\n"}}
    half_done = {"write": HELPER["write"] | {"tests/conftest.py": ""}}
    story.write_script(
        building=[
            wrong | {"say": [ANSWER]},
            half_done | stop_at_limit(resetsAt=find_reset(3 * HOUR)),
            # Someone who starts it too early must not lose the files either.
            stop_at_limit(uses_tokens=False, resetsAt=find_reset(3 * HOUR)),
            WRITE_CODE | {"say": [ANSWER]},
        ]
    )

    for tasks in (2, 3):
        run_to_the_end(story, logins)
        assert story.list_stages()[-1] == ("building", 1, "queued")
        assert len(story.list_tasks("building")) == tasks
    # The wait isn't over, but a start by hand tries at once.
    run_to_the_end(story, logins)

    assert list_continued(story) == [("building", 2), ("building", 3)]
    task = read_task(story, "building", 3)
    assert "helper.py" in task
    assert "conftest.py" not in task
    assert story.list_stages()[3] == ("building", 1, "passed")
    assert story.list_stages()[-1] == MERGED
    assert "helper.py" in run_git(story.repository, "ls-tree", "-r", "main")


def test_a_limited_architect_starts_again(story, logins, monkeypatch):
    """The architect is given leftover files, or its step hides the interruption."""
    use_claude(story, monkeypatch, "architect")
    limited = JUNK | stop_at_limit(resetsAt=find_reset(3 * HOUR))
    story.write_script(architecture_check=[limited, {"say": [ANSWER]}], **LAST_STEP)

    run_to_the_end(story, logins)
    assert story.list_stages() == [(FIRST_STEP, 0, "queued")]
    run_to_the_end(story, logins)

    assert list_continued(story) == []
    assert story.list_stages()[0] == (FIRST_STEP, 0, "passed")
    assert (
        "Interrupted once, then continued. This used no fix round. "
        "The time includes the pause."
    ) in read_only_attempt(story, FIRST_STEP)


@pytest.mark.parametrize(
    "limits",
    [
        [tell_limit()],
        [tell_limit(status="allowed_warning")],
        [tell_limit(unifiedWindows=NESTED)],
        [tell_limit(status="rejected"), tell_limit()],
    ],
    ids=["real message", "warning", "other field", "no longer rejected"],
)
def test_other_messages_are_no_limit(story, logins, monkeypatch, test_ledger, limits):
    """The factory waits although Claude's last message did not refuse the work."""
    use_claude(story, monkeypatch, "architect")
    failing = {"say": [TOKENS, *limits, NO_ANSWER], "exit": 1}
    story.write_script(architecture_check=[failing, failing])

    run_to_the_end(story, logins)

    assert list_waits(test_ledger) == []
    assert story.list_stages() == [(FIRST_STEP, 0, "blocked")]
    assert len(story.list_tasks(FIRST_STEP)) == 2
    assert ask_for_work(story, logins) == "No work.\n"


@pytest.mark.parametrize("status", ["allowed", "rejected"])
def test_an_answer_counts_whatever_the_limit_says(
    story, logins, monkeypatch, test_ledger, status
):
    """An answer is thrown away because of a message about a limit."""
    use_claude(story, monkeypatch, "architect")
    answering = {"say": [TOKENS, tell_limit(status=status), ANSWER]}
    story.write_script(architecture_check=[answering], **LAST_STEP)

    run_to_the_end(story, logins)

    assert list_waits(test_ledger) == []
    assert len(story.list_tasks(FIRST_STEP)) == 1
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize("ending", ["time", "cost"])
def test_an_agents_own_limits_still_use_a_fix_round(
    story, logins, monkeypatch, test_ledger, ending
):
    """An agent that reached its time or cost limit is started again for free."""
    use_claude(story, monkeypatch, "lead")
    refused = tell_limit(status="rejected", resetsAt=find_reset(3 * HOUR))
    too_costly = NO_ANSWER | {
        "modelUsage": ANSWER["modelUsage"],
        "total_cost_usd": 1.5,
    }
    stopped = {
        "time": {"say": [TOKENS, refused], "sleep": 60},
        "cost": {"say": [TOKENS, refused, too_costly], "exit": 1},
    }
    story.change_agent("lead", time_limit_seconds=8)
    story.write_script(building=[stopped[ending], WRITE_CODE | {"say": [ANSWER]}])

    run_to_the_end(story, logins)

    assert list_waits(test_ledger) == []
    assert story.list_stages()[2:4] == [
        ("building", 0, "failed"),
        ("building", 1, "passed"),
    ]


def test_the_fourth_limit_with_tokens_asks_at_once(story, logins, monkeypatch):
    """The step is tried forever, a limit without tokens counts, or more is started."""
    use_claude(story, monkeypatch, "lead")
    reset = find_reset(3 * HOUR)
    story.write_script(
        building=[
            stop_at_limit(uses_tokens, resetsAt=reset)
            for uses_tokens in (True, False, True, True, True)
        ]
    )

    for _ in range(4):
        run_to_the_end(story, logins)
        assert story.list_stages()[-1] == ("building", 0, "queued")
    add_story(story, "Second")
    run_to_the_end(story, logins)

    assert story.list_stages()[2:] == [
        ("building", 0, "blocked"),
        (FIRST_STEP, 0, "queued"),
    ]
    assert len(story.list_tasks("building")) == 5
    assert len(story.list_tasks(FIRST_STEP)) == 1
    assert GIVE_UP in ShownPage(load_source(story)).read_shown()


def test_no_other_story_is_started_at_a_limit(story, logins, monkeypatch):
    """Every queued story runs into the same limit, one after the other."""
    use_claude(story, monkeypatch, "architect")
    add_story(story, "Second")
    limited = stop_at_limit(resetsAt=find_reset(3 * HOUR))
    story.write_script(architecture_check=[limited, limited])

    run_to_the_end(story, logins)

    assert story.list_stages() == [(FIRST_STEP, 0, "queued")] * 2
    assert len(story.list_runs()) == 1


@pytest.mark.parametrize(
    ("kind", "seconds_ahead", "name"),
    [
        ("five_hour", 4 * HOUR, "5 hour "),
        ("five_hour", 7 * HOUR, "weekly "),
        # The story only says how a weekly kind starts, so this ending is made up.
        ("seven_day_something", HOUR, "weekly "),
        ("seven_day", 7 * DAY + 20 * HOUR, "weekly "),
        ("something_else", 5 * HOUR, ""),
        (None, 7 * HOUR, "weekly "),
    ],
)
def test_check_work_names_the_limit_and_its_reset(
    story, logins, monkeypatch, kind, seconds_ahead, name
):
    """The owner reads the wrong kind of limit, or the wrong time."""
    use_claude(story, monkeypatch, "architect")
    reset = find_reset(seconds_ahead)
    limited = stop_at_limit(rateLimitType=kind, resetsAt=reset)
    story.write_script(architecture_check=[limited])

    run_to_the_end(story, logins)

    assert ask_for_work(story, logins) == (
        f"Waiting for your {name}Claude limit until {show_time(reset)}.\n"
    )


@pytest.mark.parametrize(
    ("kind", "seconds_ahead", "name"),
    [
        (None, None, ""),
        ("five_hour", -HOUR, "5 hour "),
        ("seven_day", 8 * DAY + HOUR, "weekly "),
    ],
    ids=["missing", "past", "too far"],
)
def test_without_a_usable_reset_the_next_try_is_in_half_an_hour(
    story, logins, monkeypatch, kind, seconds_ahead, name
):
    """The factory waits for a wrong time, or starts over and over."""
    use_claude(story, monkeypatch, "architect")
    reset = None if seconds_ahead is None else find_reset(seconds_ahead)
    limited = stop_at_limit(rateLimitType=kind, resetsAt=reset)
    story.write_script(architecture_check=[limited])
    started = datetime.now().astimezone()

    run_to_the_end(story, logins)

    assert ask_for_work(story, logins) in [
        f"Waiting for your {name}Claude limit until {moment}.\n"
        for moment in list_times_in_half_an_hour(started)
    ]


def test_the_wait_ends_by_itself(story, logins, monkeypatch):
    """The wait never ends, looking changes something, or the page still shows it."""
    use_claude(story, monkeypatch, "architect")
    limited = stop_at_limit(resetsAt="in 15 seconds")
    story.write_script(architecture_check=[limited, {"say": [ANSWER]}], **LAST_STEP)
    run_to_the_end(story, logins)
    before = read_ledger(story), story.config.status_page.read_text()

    answer = ask_for_work(story, logins)
    assert re.fullmatch(
        r"Waiting for your 5 hour Claude limit until [^\n]+\.\n", answer
    )
    assert (read_ledger(story), story.config.status_page.read_text()) == before

    work = "Work: Check against decisions of Add numbers\n"
    wait_until(lambda: ask_for_work(story, logins) == work)
    page = ShownPage(load_source(story)).read_shown()
    assert f"{SENTENCE} {HEADING}" in page
    assert "The runner is off." in page
    run_to_the_end(story, logins)
    assert story.list_stages()[-1] == MERGED


@pytest.mark.parametrize(
    ("kind", "seconds_ahead", "name"),
    [
        ("five_hour", 3 * HOUR, "5 hour "),
        ("seven_day", 4 * DAY, "weekly "),
        (None, None, ""),
    ],
    ids=["5 hours", "weekly", "nameless"],
)
def test_the_page_shows_the_wait_below_the_counts(
    story, logins, monkeypatch, kind, seconds_ahead, name
):
    """The page hides why nothing happens, or asks the owner to do something."""
    use_claude(story, monkeypatch, "architect")
    reset = None if seconds_ahead is None else find_reset(seconds_ahead)
    limited = stop_at_limit(rateLimitType=kind, resetsAt=reset)
    story.write_script(architecture_check=[limited])
    started = datetime.now().astimezone()

    run_to_the_end(story, logins)

    if reset is None:
        lines = [
            f"Claude gave no reset time. The next try is after {moment}."
            for moment in list_times_in_half_an_hour(started)
        ]
    else:
        lines = [f"It resets {show_time(reset)}. Then the work goes on by itself."]
    expected = [
        f"{SENTENCE} Waiting for your {name}Claude limit {line} {HEADING}"
        for line in lines
    ]
    # First the page that the factory left, then one written while it is off.
    for source in (story.config.status_page.read_text(), load_source(story)):
        page = ShownPage(source).read_shown()
        assert any(text in page for text in expected), page[:500]
        assert "The runner is off" not in page
        assert "<title>(0) Factory status</title>" in source


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
def test_the_wait_is_not_blue(story, logins, monkeypatch, is_dark):
    """The wait looks like something that needs the owner."""
    use_claude(story, monkeypatch, "architect")
    limited = stop_at_limit(resetsAt=find_reset(3 * HOUR))
    story.write_script(architecture_check=[limited])

    run_to_the_end(story, logins)

    source = story.config.status_page.read_text()
    assert "Waiting for your 5 hour Claude limit" in ShownPage(source).read_shown()
    page = StyledPage(source, is_dark=is_dark)
    [holders] = page.find_holders(r"Waiting for your 5 hour .* goes on by itself\.")
    for holder in holders:
        # The page's grays differ by up to 27 here, and its two blues by over 100.
        red, _, blue = page.read_text_color(holder)
        assert blue - red < 60
        # The page's plain backgrounds differ by up to 21, and its pale blue by 31.
        red, _, blue = page.read_background_color(holder)
        assert blue - red < 28


def test_each_limit_is_recorded(story, logins, monkeypatch, test_ledger):
    """A later story can't count the limits, because one of them is incomplete."""
    use_claude(story, monkeypatch, "lead")
    reset = find_reset(3 * HOUR)
    story.write_script(
        building=[
            stop_at_limit(resetsAt=reset),
            stop_at_limit(uses_tokens=False, rateLimitType="seven_day", resetsAt=None),
        ]
    )
    started = datetime.now(UTC)

    run_to_the_end(story, logins)
    between = datetime.now(UTC)
    run_to_the_end(story, logins)
    ended = datetime.now(UTC)

    waits = [list(wait.values()) for wait in list_waits(test_ledger)]
    assert len(waits) == 2
    # The columns can have any names, so this looks for the values.
    for wait, run in zip(waits, story.list_runs()[-2:], strict=True):
        assert run["id"] in wait
    kinds = [" ".join(v for v in wait if isinstance(v, str)) for wait in waits]
    assert re.search("5|five", kinds[0])
    assert re.search("week|seven", kinds[1])
    hit, *later = sorted(v for v in waits[0] if isinstance(v, datetime))
    assert started <= hit <= between
    # The reset and the next try are the same moment.
    assert later == [datetime.fromtimestamp(reset, UTC)] * 2
    hit, next_try = sorted(v for v in waits[1] if isinstance(v, datetime))
    assert between <= hit <= ended
    half_an_hour = timedelta(minutes=30)
    assert between + half_an_hour <= next_try <= ended + half_an_hour
    assert None in waits[1]
