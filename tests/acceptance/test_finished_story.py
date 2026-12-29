"""A finished story is shown only while it is opened from the map.

No browser runs here and no script does. shown_page.py works out from the page's styles
what is shown. That the page updates again after "Back to the map" is checked at the
demo. test_story_opens_from_the_map.py has the whole text of home.
"""

import re

import pytest
from test_open_step import claim, do_next, finish, start_run
from test_story_explains_itself import OLD_BODY, TIME
from test_story_keeps_its_breakdown import describe_demo
from test_story_opens_from_the_map import find_entry_id, load_page
from test_story_path import move_to
from test_what_we_are_building import add

from factory import ledger
from factory.ledger import NextJob, Result

# Copied from the page as it was while home still listed this story under "Done".
OPENED = """
Story Kettle · merged TIME
Back to the map Sums are done for me Effort: Lantern
Merged means finished and part of your factory.
This story is older than the breakdown, so it has no simple words, choices or signs
that it worked.
Before and after Before Sums are done by hand After Sums are done for me
Steps
Check against decisions: done
Factory: The architect found no conflict with what you decided.
Attempt 1: Passed · N s Because No cost recorded
Write tests: done
Factory: The new tests failed, as they should, because nothing was built yet.
Attempt 1: Passed · N s Because No cost recorded
Build: done Passed on attempt 2. Factory: All automatic checks passed.
Attempt 1: Sent back · N s Unclear No tests No cost recorded
Attempt 2: Passed · fix round 1 · N s Built Claude plan (est.) $0.30
Review: done Factory: The reviewer found nothing that had to be fixed first.
Attempt 1: Passed · fix round 1 · N s Clear No cost recorded
Pull request and demo: done
Asked you on attempt 1. You approved. Factory: It was ready for you to try.
Attempt 1: Asked you · fix round 1 · N s Please try it You approved: Go on
No cost recorded
Merge: done Factory: The change is now part of your factory.
Attempt 1: Passed · N s Because No cost recorded
Record what changed: done Factory: The architect wrote down what changed.
Attempt 1: Passed · fix round 1 · N s Noted No cost recorded
Pull request Pull request
A pull request is the page on GitHub that shows everything that changed.
The rest of what you approved
You can see the difference Yes
Criteria The sum of two numbers is right Text is turned away
What it cost Claude plan (est.) $0.30
The Claude plan amount is an estimate, not a bill. Copilot is charged. Planning is not
included.
"""
# What a script can ask a browser to learn whether something is in view.
ASKS_WHAT_IS_VISIBLE = re.compile(
    r"checkVisibility|getClientRects|getBoundingClientRect|getComputedStyle"
    r"|offset(Parent|Width|Height)|client(Width|Height)|:target|location\.hash"
)


@pytest.fixture
def merged_story(factory):
    """A story that was sent back once, asked the owner at the demo, and merged."""
    effort_id = add(factory, "epic", "Lantern")
    story_id = add(factory, "story", "Kettle", effort_id, OLD_BODY)
    move_to(factory, "building")
    do_next(factory, "failed", "Unclear", ["No tests"], next_job=NextJob("building", 1))
    job_id = claim(factory)
    run_id = start_run(factory, story_id, job_id, estimated_cost_usd="0.30")
    ledger.finish_run(factory.runner, run_id, "succeeded")
    finish(factory, job_id, "passed", "Built", next_job=NextJob("reviewing", 1))
    do_next(factory, "passed", "Clear", next_job=NextJob("demo", 1))
    demo = Result(
        "waiting_on_owner",
        "Please try it",
        evidence=describe_demo(OLD_BODY),
        stage_if_approved="merging",
    )
    ledger.record_result(factory.runner, claim(factory), demo, run_id=None)
    factory.answer(approved=True, reason="Go on")
    do_next(factory, "passed", next_job=NextJob("architecture_record", 1))
    do_next(factory, "passed", "Noted")
    return factory


def test_a_finished_story_is_shown_in_full_only_while_it_is_opened(merged_story):
    """Home still shows a part of the story, or the opened story loses or moves one."""
    page = load_page(merged_story)

    entry_id = find_entry_id(page, "Kettle")
    entry = page.find(entry_id)
    shown = re.sub(TIME, "TIME", page.read_shown(entry_id, within=entry))
    assert re.sub(r"· \d+ s\b", "· N s", shown) == " ".join(OPENED.split())
    assert page.read_shown(within=entry) == "", "Home shows a finished story"


def test_only_what_is_visible_stops_the_reload(factory):
    """A step left open in a story that is out of view stops the page from updating.

    It only checks that the script asks what is visible, in one of the usual ways.
    """
    page = load_page(factory)

    [script] = [element for element in page.elements if element.tag == "script"]
    text = " ".join(script.children)
    assert "location.reload" in text
    assert ASKS_WHAT_IS_VISIBLE.search(text), "Whatever is open stops the reload"
