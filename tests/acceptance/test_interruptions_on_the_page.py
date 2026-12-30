"""The status page says that a step was interrupted, and what that means."""

import re
from decimal import Decimal

import pytest
from interruptions import (
    STILL_BUSY,
    WAIT,
    run_to_the_end,
    start,
    stop_during,
    wait_until,
)
from project import WRITE_CODE
from test_open_step import read_only_attempt
from test_story_path import read_page

MISSING_COST = (
    "Claude gave no cost for the interrupted part, so the real amount is higher."
)


def test_a_continued_step_says_so_while_it_runs(story, logins):
    """A step that goes on after a stop looks as if it had just started."""
    story.write_script(building=[WRITE_CODE | STILL_BUSY, {"shell": WAIT}])
    stop_during(story, logins, "building")

    process = start(story, logins)
    try:
        wait_until((story.folder / "reached").exists)
        page = read_page(story).read_text()
    finally:
        (story.folder / "released").touch()
        process.wait()

    assert re.search(
        r"Add numbers · by the lead, since \w+ \w+ \d+, \d\d:\d\d, "
        r"continued after an interruption",
        page,
    )


@pytest.mark.parametrize(
    ("costs", "times", "total"),
    [([None], "once", "3.10"), ([1.2, 1.2], "2 times", "5.50")],
    ids=["once, without a cost", "twice, with costs"],
)
def test_an_interrupted_attempt_explains_its_time_and_cost(
    story, logins, costs, times, total
):
    """An interruption looks like an attempt, or its missing cost stays hidden."""
    # Together the runs can cost more than this, but each one has the full limit.
    story.change_agent("lead", cost_cap_usd=Decimal(4))
    interrupted = [
        WRITE_CODE
        | STILL_BUSY
        | {"say": [{"usage": {"input_tokens": 42, "estimated_cost_usd": cost}}]}
        for cost in costs
    ]
    answer = {"verdict": "passed", "reason": "Fine", "problems": []}
    usage = {"input_tokens": 9, "estimated_cost_usd": 3.1}
    last = WRITE_CODE | {"say": [{"usage": usage}, {"answer": answer}]}
    story.write_script(building=[*interrupted, last])

    for _ in costs:
        stop_during(story, logins, "building")
    run_to_the_end(story, logins)

    attempt = read_only_attempt(story, "building")
    assert (
        f"Interrupted {times}, then continued. This used no fix round. "
        "The time includes the pause."
    ) in attempt
    assert f"Claude plan (est.) ${total}" in attempt
    assert (MISSING_COST in attempt) == (None in costs)
    # The other steps have no cost either, but nothing interrupted them.
    page = read_page(story).read_text()
    assert page.count(", then continued.") == 1
    assert page.count(MISSING_COST) == costs.count(None)
