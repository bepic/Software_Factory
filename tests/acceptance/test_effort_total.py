"""Each effort on the map ends with what it has cost so far.

No browser runs here and no script does. shown_page.py and styled_page.py explain how
they read a saved page. The tests expect:

- The card of an effort is one element, with its description, its stories and its total.
- The total is the last thing in the card, and starts with its heading.
- A link to a total leads to an element inside that card whose text starts with the
  heading.
- An amount or a number and the full stop after it have no markup in between.

The words of a whole page, with an effort whose name has markup in it, are checked in
test_story_opens_from_the_map.py. Spacing, and colors other than those of text, are
checked at the demo.
"""

import re
from decimal import Decimal

import pytest
from styled_page import StyledPage
from test_open_step import claim, finish
from test_story_keeps_its_breakdown import spend
from test_story_opens_from_the_map import find_part, load_page, read_id
from test_story_path import finish_job, move_to
from test_what_we_are_building import add, describe, promise, read_between

from factory import ledger
from factory.ledger import NextJob, Usage
from factory.status_page import write_status_page

HEADING = "What this effort has cost so far"
PLAN_NOTE = (
    "You pay nothing extra for this. Your plan covers it. The amount is an estimate "
    "of what the work would cost without the plan."
)
COPILOT_NOTE = "This is charged, on top of your Claude plan."
LAST_NOTE = (
    "This counts all work on the stories above, also on unfinished ones, and on this "
    "effort's hidden tests. Planning comes on top. It is recorded only for the whole "
    'workstream: see "Cost by workstream" at the bottom.'
)
ABOUT_STORY_COSTS = "What each story has cost."
LINK_LINE = "The total of an effort stands below its stories on the map:"


def show_plan(amount):
    return f"Claude plan: about ${amount} {PLAN_NOTE}"


def show_copilot(amount):
    return f"Copilot: ${amount} {COPILOT_NOTE}"


def show_missing(number):
    return (
        f"Times an agent finished without a recorded cost: {number}. "
        "The real amounts may be higher."
    )


def on_plan(outcome, amount=None):
    """Describe a run on the Claude plan. One without an outcome is still going."""
    return outcome, "subscription", {"estimated_cost_usd": amount} if amount else {}


def on_copilot(outcome, amount=None):
    return outcome, "token_billed", {"charged_cost_usd": amount} if amount else {}


def build_story(factory, name, effort_id, *runs):
    """Approve a story and give its build these runs. Return the job, still going."""
    story_id = add(factory, "story", name, effort_id)
    move_to(factory, "building")
    job_id = claim(factory)
    for outcome, billing, cost in runs:
        spend(factory, story_id, job_id, outcome, billing, **cost)
    return job_id


def merge_built_story(factory, job_id):
    finish(factory, job_id, "passed", next_job=NextJob("reviewing", 0))
    for stage in ("demo", "merging", "architecture_record"):
        finish_job(factory, "passed", next_job=NextJob(stage, 0))
    finish_job(factory, "passed")


def spend_without_job(factory, agent, subject_id, stage, outcome, amount):
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.runner, "agent", agent),
        subject_id=subject_id,
        stage=stage,
        tool="stand-in",
        model="none",
        billing="subscription",
    )
    if amount:
        usage = Usage(estimated_cost_usd=Decimal(amount))
        ledger.record_usage(factory.runner, run_id, usage)
    ledger.finish_run(factory.runner, run_id, outcome)


def write_hidden_test(factory, effort_id, outcome, amount=None):
    """Record a run as src/factory/examples.py does when it writes a hidden test."""
    spend_without_job(factory, "examiner", effort_id, "demo", outcome, amount)


def plan_work(factory, workstream_id, outcome, amount=None):
    """Record a run as src/factory/planning.py does."""
    spend_without_job(factory, "planner", workstream_id, "planning", outcome, amount)


def find_card(page, effort, story):
    """Return the smallest element with an effort's description and this story."""
    return [
        element
        for element in page.elements
        if describe(effort) in element.read_text()
        and promise(story) in element.read_text()
    ][-1]


def read_total(factory, effort, last_story):
    """Return all that follows the heading of the total in the card of an effort."""
    page = load_page(factory)
    text = page.read_shown(within=find_card(page, effort, last_story))
    assert text.count(HEADING) == 1, f"The card has no one total: {text}"
    stories, total = text.split(HEADING)
    assert stories.endswith(f" {last_story} "), f"The total comes too early: {text}"
    return total.strip()


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        (
            [on_copilot("succeeded", "6.35"), on_plan("succeeded", "41.2")],
            [show_plan("41.20"), show_copilot("6.35"), LAST_NOTE],
        ),
        # Rounding each run before adding them up would give $0.30.
        ([on_plan("succeeded", "0.104")] * 3, [show_plan("0.31"), LAST_NOTE]),
        ([on_copilot("succeeded", "0.5")], [show_copilot("0.50"), LAST_NOTE]),
        # A charge of nothing is recorded too, so it is neither left out nor missing.
        ([on_copilot("succeeded", "0.00")], [show_copilot("0.00"), LAST_NOTE]),
        ([], ["No cost recorded"]),
        ([on_plan("failed")], ["No cost recorded", show_missing(1)]),
    ],
    ids=["both", "only plan", "only Copilot", "charge of 0", "no runs", "all missing"],
)
def test_the_card_of_an_effort_ends_with_its_total(factory, runs, expected):
    """A word, amount or note is wrong, or the total is not at the end of the card."""
    lantern = add(factory, "epic", "Lantern")
    build_story(factory, "Opener", lantern)
    build_story(factory, "Kettle", lantern, *runs)

    assert read_total(factory, "Lantern", "Kettle") == " ".join(expected)


def test_the_total_counts_every_run_of_the_effort_and_no_other(factory):
    """A lost run, an ended story or a hidden test is left out, or planning is added."""
    workstream_id = ledger.register_entity(factory.owner, "workstream", "Factory")
    lantern = add(factory, "epic", "Lantern", workstream_id)
    walnut = add(factory, "epic", "Walnut", workstream_id)
    # Each amount is twice the one before, so a wrong sum tells which run it is.
    merged_runs = [on_plan("succeeded", "0.01"), on_plan("killed", "0.02")]
    merge_built_story(factory, build_story(factory, "Opener", lantern, *merged_runs))
    ended_runs = [on_plan("failed", "0.04"), on_plan("killed", "0.08")]
    ended_job = build_story(factory, "Teapot", lantern, *ended_runs)
    finish(factory, ended_job, "failed")
    copilot_runs = [
        on_copilot("succeeded", "0.01"),
        on_copilot("failed", "0.02"),
        on_copilot("killed", "0.04"),
        on_copilot(None, "0.08"),
    ]
    build_story(factory, "Kettle", lantern, on_plan(None, "0.16"), *copilot_runs)
    write_hidden_test(factory, lantern, "succeeded", "0.32")
    write_hidden_test(factory, lantern, "failed", "0.64")

    write_hidden_test(factory, walnut, "succeeded", "1.28")
    plan_work(factory, workstream_id, "succeeded", "2.56")
    others = [on_plan("succeeded", "5.12"), on_copilot("succeeded", "5.12")]
    build_story(factory, "Violin", walnut, *others)
    build_story(factory, "Anchor", workstream_id, *others)

    shown = read_total(factory, "Lantern", "Kettle")
    assert shown == f"{show_plan('1.27')} {show_copilot('0.15')} {LAST_NOTE}"


def test_a_story_that_moved_counts_only_for_its_effort_now(factory):
    """The cost stays with the old effort, or both efforts count it."""
    lantern = add(factory, "epic", "Lantern")
    walnut = add(factory, "epic", "Walnut")
    build_story(factory, "Kettle", lantern, on_plan("succeeded", "0.10"))
    build_story(factory, "Violin", lantern, on_plan("succeeded", "0.20"))
    build_story(factory, "Saddle", walnut, on_plan("succeeded", "0.40"))
    add(factory, "story", "Violin", walnut)

    lantern_total = read_total(factory, "Lantern", "Kettle")
    assert lantern_total == f"{show_plan('0.10')} {LAST_NOTE}"
    walnut_total = read_total(factory, "Walnut", "Saddle")
    assert walnut_total == f"{show_plan('0.60')} {LAST_NOTE}"


def test_only_finished_runs_of_the_effort_count_as_missing(factory):
    """A run that is going counts as missing, or one without a charge does not."""
    workstream_id = ledger.register_entity(factory.owner, "workstream", "Factory")
    lantern = add(factory, "epic", "Lantern", workstream_id)
    walnut = add(factory, "epic", "Walnut", workstream_id)
    only_an_estimate = ("succeeded", "token_billed", {"estimated_cost_usd": "9"})
    missing = [on_plan("succeeded"), on_copilot("failed"), only_an_estimate]
    not_missing = [
        on_plan("succeeded", "0.30"),
        on_copilot("succeeded", "0.16"),
        on_plan(None),
        on_copilot(None),
    ]
    build_story(factory, "Kettle", lantern, *missing, *not_missing)
    write_hidden_test(factory, lantern, "killed")

    build_story(factory, "Violin", walnut, on_plan("failed"))
    write_hidden_test(factory, walnut, "failed")
    plan_work(factory, workstream_id, "killed")

    shown = read_total(factory, "Lantern", "Kettle")
    amounts = f"{show_plan('0.30')} {show_copilot('0.16')}"
    assert shown == f"{amounts} {LAST_NOTE} {show_missing(4)}"


def test_an_effort_without_stories_has_no_total(factory):
    """An effort with hidden tests but no stories shows a total."""
    lantern = add(factory, "epic", "Lantern")
    build_story(factory, "Kettle", lantern, on_plan("succeeded", "0.30"))
    walnut = add(factory, "epic", "Walnut")
    write_hidden_test(factory, walnut, "succeeded", "0.40")

    assert read_total(factory, "Lantern", "Kettle")
    text = load_page(factory).read_shown()
    in_walnut = read_between(text, describe("Walnut"), "Waiting on you")
    assert in_walnut.strip() == "No stories yet"


def list_cost_links(page):
    """List the links that are shown under "Cost by story"."""
    links = [element for element in page.list_shown() if element.tag == "a"]
    return [link for link in links if find_part(page, link) == "Cost by story"]


def test_cost_by_story_links_to_the_total_of_each_effort(factory):
    """A link is missing, leads to another effort, or hides the rest of the page."""
    add(factory, "epic", "Copper")
    build_story(factory, "Anchor", None, on_plan("succeeded", "0.30"))
    page = load_page(factory)
    assert ABOUT_STORY_COSTS in page.read_shown()
    assert LINK_LINE not in page.read_shown(), "The line has no effort to lead to"
    assert not list_cost_links(page)

    last_stories = {"Lantern": "Kettle", "Walnut": "Violin"}
    lantern, walnut = (add(factory, "epic", effort) for effort in last_stories)
    build_story(factory, "Kettle", lantern, on_plan("succeeded", "0.10"))
    # An effort without any cost has a total too, which says so.
    build_story(factory, "Violin", walnut)

    page = load_page(factory)
    assert f"Cost by story {ABOUT_STORY_COSTS} {LINK_LINE} " in page.read_shown()
    links = list_cost_links(page)
    assert sorted(link.read_text() for link in links) == sorted(last_stories)
    for link in links:
        effort, target_id = link.read_text(), read_id(link)
        target = page.find(target_id)
        assert target.read_text().startswith(HEADING), target.read_text()[:200]
        card = find_card(page, effort, last_stories[effort])
        assert target in card.list_elements(), f"{effort} leads to another effort"
        assert page.read_shown(target_id) == page.read_shown()


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
def test_amounts_are_larger_than_the_grey_notes(factory, is_dark):
    """An amount is small or blue, or a note looks as important as an amount."""
    runs = [
        on_plan("succeeded", "0.30"),
        on_copilot("succeeded", "0.16"),
        on_plan("failed"),
    ]
    build_story(factory, "Kettle", add(factory, "epic", "Lantern"), *runs)
    write_status_page(factory.runner, factory.config.status_page)
    page = StyledPage(factory.config.status_page.read_text(), is_dark=is_dark)
    card = find_card(page, "Lantern", "Kettle")

    def list_looks(text):
        """List the size and color of every place in the card that shows this."""
        return {
            (page.read_font_size(holder), page.read_text_color(holder))
            for place in page.find_holders(re.escape(text), within=card)
            for holder in place
        }

    [(_, normal)] = list_looks(describe("Lantern"))
    [(_, grey)] = list_looks("1 story in this effort")
    for text in (HEADING, "Claude plan: about $0.30", "Copilot: $0.16"):
        for size, color in list_looks(text):
            assert size >= 16, f"{text} is {size} px"
            assert color in (normal, grey), f"{text} has the color {color}"
    for note in (PLAN_NOTE, COPILOT_NOTE, LAST_NOTE, show_missing(1)):
        assert list_looks(note) == {(14, grey)}, note
