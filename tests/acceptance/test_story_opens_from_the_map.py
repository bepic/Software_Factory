"""A story on the map is a link that opens only that story's entry.

No browser runs here. The tests read a saved page without running its script, and
shown_page.py works out from the page's styles what a browser would show. It explains
which styles it can read. The tests expect:

- A story on the map is an <li> with one link, whose address is "#" and an id.
- The element with that id is the whole entry: the <h3> with the story's name, the
  seven steps and everything else in it.
- What is not in view is hidden with `display: none`.
- "Back to the map" is a link to the story's <li> on the map, or to something in it.
"""

import re

import pytest
from shown_page import ShownPage
from test_open_step import start_run
from test_story_explains_itself import OLD_BODY, TIME
from test_story_path import bring_into_state, finish_job, move_to
from test_what_we_are_building import (
    TITLE,
    add,
    end_story,
    merge_story,
    promise,
    propose,
    says_it_lacks,
)

from factory import ledger
from factory.ledger import Result
from factory.status_page import write_status_page

EFFORT = "Sums & <i>totals</i>"
PULL_REQUEST = "https://github.com/a/b/pull/1"
# Worded as in src/factory/drift.py, which can find both for one story.
MISMATCHES = [
    "main already has this story's work, which the ledger doesn't expect",
    "Branch story-1 is at 1234567890, but the ledger says 0987654321",
]
BOLD_LINES = {
    "Opener": "Sums are done for me.",
    "Teapot": promise("Teapot"),
    "Kettle": promise("Kettle"),
    "Violin": promise("Violin"),
    "Saddle": promise("Saddle"),
    "Ribbon": promise("Ribbon"),
    "Anchor": promise("Anchor"),
}
# All words of the page while no story is opened. The list of changes is left out, and
# STEPS stands for the seven steps and CARD for the words of the card.
WHOLE_PAGE = """
Factory status Written TIME
1 story is running. 1 story is queued.
2 questions wait for you. 5 things are blocked. CARD
What we are building and why
Your goals, the efforts that work toward them, and all their stories.
Tap a story to open it.
Goal Harbor Why harbor matters.
Effort Sums & <i>totals</i> Why sums & <i>totals</i> matters.
6 stories in this effort
1 merged, 4 under way, 1 ended without merging.
Merged means finished and part of your factory.
Story merged Sums are done for me. Opener
Story ended without merging You get teapot. Teapot
Story Step 5 of 7: Pull request and demo, waiting on you You get kettle. Kettle
Story Step 1 of 7: Check against decisions, blocked You get violin. Violin
Story Step 3 of 7: Build, running You get saddle. Saddle
Story Step 1 of 7: Check against decisions, blocked You get ribbon. Ribbon
What this effort has cost so far
Claude plan: about $0.30
You pay nothing extra for this. Your plan covers it.
The amount is an estimate of what the work would cost without the plan.
This counts all work on the stories above, also on unfinished ones, and on this
effort's hidden tests. Planning comes on top. It is recorded only for the whole
workstream: see "Cost by workstream" at the bottom.
Stories without an effort
Story Step 1 of 7: Check against decisions, queued You get anchor. Anchor
Waiting on you
What needs your answer before it can go on.
Story Kettle · since TIME Please try it Cents are cut off
Before Nothing is added After Numbers are added Pull request
factory approve jN factory decline jN "reason" Declining sends it back to the lead.
STEPS
New goal: Meadow · from Test owner, TIME Needed Text Why meadow matters.
factory approve pN factory decline pN "reason"
Blocked
What is stuck or doesn't match git, and why.
Story Violin · since TIME Because
factory approve jN factory decline jN "reason" Declining ends the story. STEPS
Story Kettle · doesn't match git, found TIME
main already has this story's work, which the ledger doesn't expect STEPS
Story Kettle · doesn't match git, found TIME
Branch story-1 is at 1234567890, but the ledger says 0987654321 STEPS
Story Ribbon · doesn't match git, found TIME
main already has this story's work, which the ledger doesn't expect STEPS
Story Ribbon · doesn't match git, found TIME
Branch story-1 is at 1234567890, but the ledger says 0987654321 STEPS
Running
What the factory is working on now, or will start next.
The runner is off. Start it with factory run
Story Saddle · by the lead, since TIME STEPS
Story Anchor · queued STEPS
Changed so far
What has happened in the factory, newest first.
Cost by workstream
What everything has cost so far.
Tokens Claude plan (est.) In progress None 0 $0.30 $0.30
Cost by story
What each story has cost.
The total of an effort stands below its stories on the map: Sums & <i>totals</i>
Tokens Claude plan (est.) In progress Saddle 0 $0.30 $0.30
Cost by stage
What each kind of work has cost.
Tokens Claude plan (est.) In progress Building 0 $0.30 $0.30
"""
# All words of the card "Factory health". Its boxes may show the names of the stories.
CARD = re.compile(
    r"\bFactory health ! Needs a look "
    r"2 of your last 2 stories ran without trouble\. "
    r"5 things? (?:is|are) blocked now\. "
    r"(?:✓|Opener|Teapot|no trouble|older|newest|[:,·]|\s)+ Which part breaks "
    r"Check against decisions:? no trouble Write tests:? no trouble "
    r"Build:? no trouble Review:? no trouble Pull request and demo:? no trouble "
    r"Merge:? no trouble Record what changed:? no trouble(?= What we are)"
)
STEPS_SHOWN = re.compile(
    r"Check against decisions: .*? Record what changed: still to come"
)


def wait_at_demo(factory):
    evidence = {
        "before": "Nothing is added",
        "after": "Numbers are added",
        "problems": ["Cents are cut off"],
        "pull_request": PULL_REQUEST,
    }
    job_id = ledger.claim_job(factory.runner, "test runner")
    outcome = Result(
        "waiting_on_owner",
        "Please try it",
        evidence=evidence,
        stage_if_approved="merging",
        stage_if_declined="building",
    )
    ledger.record_result(factory.runner, job_id, outcome, run_id=None)


def record_mismatches(factory, *story_ids):
    flags = [
        {"story_id": story_id, "detail": detail}
        for story_id in story_ids
        for detail in MISMATCHES
    ]
    ledger.record_drift(factory.runner, flags)


@pytest.fixture
def busy_factory(factory):
    """A story in every state. Only Anchor has no effort."""
    effort_id = add(factory, "epic", EFFORT, add(factory, "goal", "Harbor"))
    old_body = OLD_BODY | {"after": "Sums are done for me. I only read them."}
    add(factory, "story", "Opener", effort_id, old_body)
    merge_story(factory)
    add(factory, "story", "Teapot", effort_id)
    # The owner ends it, because that is no trouble.
    bring_into_state(factory, "architecture_check", "waiting on you")
    factory.answer(approved=False)
    kettle_id = add(factory, "story", "Kettle", effort_id)
    move_to(factory, "demo")
    wait_at_demo(factory)
    add(factory, "story", "Violin", effort_id)
    bring_into_state(factory, "architecture_check", "blocked")
    saddle_id = add(factory, "story", "Saddle", effort_id)
    move_to(factory, "building")
    job_id = ledger.claim_job(factory.runner, "test runner")
    start_run(factory, saddle_id, job_id, estimated_cost_usd="0.30")
    ribbon_id = add(factory, "story", "Ribbon", effort_id)
    add(factory, "story", "Anchor")
    propose(factory, "goal", "Meadow")
    record_mismatches(factory, kettle_id, ribbon_id)
    return factory


def load_page(factory, is_old_browser=False):
    write_status_page(factory.runner, factory.config.status_page)
    return ShownPage(factory.config.status_page.read_text(), is_old_browser)


def find_part(page, element):
    """Return the title of the part of the page that an element is in."""
    before = page.elements[: page.elements.index(element)]
    titles = [other.read_text() for other in before if other.tag == "h2"]
    return titles[-1] if titles else None


def find_row(page, name):
    """Return the place of a story on the map."""
    rows = [
        element
        for element in page.elements
        if element.tag == "li"
        and name in element.read_text()
        and find_part(page, element) == TITLE
    ]
    assert len(rows) == 1, f"{name} is on the map {len(rows)} times"
    return rows[0]


def list_links(element):
    return [found for found in element.list_elements() if found.tag == "a"]


def read_id(link):
    """Return the id that a link within the page leads to."""
    address = link.attributes.get("href") or ""
    assert re.fullmatch(r"#.+", address), f"{address!r} is no place on this page"
    return address[1:]


def find_entry_id(page, name):
    """Follow the link of a story on the map, and check that it has an entry there."""
    links = list_links(find_row(page, name))
    assert len(links) == 1, f"{name} has {len(links)} links on the map, not one"
    text = links[0].read_text()
    assert name in text or BOLD_LINES.get(name, promise(name)) in text
    entry_id = read_id(links[0])
    inside = page.find(entry_id).list_elements()
    headings = [element.read_text() for element in inside if element.tag == "h3"]
    assert len(headings) == 1, f"{name} leads to {len(headings)} headings, not one"
    assert name in headings[0]
    assert len([element for element in inside if element.is_path()]) == 1
    return entry_id


def find_back_id(page, entry_id):
    shown = page.list_shown(entry_id)
    links = [link for link in shown if link.tag == "a"]
    back = [link for link in links if "Back to the map" in link.read_text()]
    assert len(back) == 1, f'"Back to the map" is shown {len(back)} times'
    return read_id(back[0])


def shorten(page):
    """Return what home shows, without what differs or what other tests cover."""
    text = page.read_shown()
    for element in page.elements:
        if element.tag == "li" and find_part(page, element) == "Changed so far":
            text = text.replace(f"{element.read_text()} ", "", 1)
    text = CARD.sub("CARD", re.sub(TIME, "TIME", text))
    text = STEPS_SHOWN.sub("STEPS", text)
    return re.sub(r"\b([jp])\d+\b", r"\1N", text)


def shows_only(page, entry_id):
    entry = page.read_shown(entry_id, within=page.find(entry_id))
    shown = page.read_shown(entry_id)
    # When the page was written may stay, because the criteria don't name it.
    return re.sub(rf"Written {TIME} ", "", shown) == f"Factory status {entry}"


def test_every_story_on_the_map_leads_to_its_own_entry(busy_factory):
    """A story in some state has no link, or two entries share one id."""
    page = load_page(busy_factory)

    entry_ids = {find_entry_id(page, name) for name in BOLD_LINES}
    assert len(entry_ids) == len(BOLD_LINES)


@pytest.mark.parametrize("is_old_browser", [False, True], ids=["new", "old"])
def test_a_story_opens_however_old_it_is(factory, is_old_browser):
    """The oldest stories have no link, or a browser hides what the link leads to."""
    names = [f"Story {letter}" for letter in "ABCDEFGHIJKLMNOPQ"]
    for name in names:
        add(factory, "story", name)
        end_story(factory)

    page = load_page(factory, is_old_browser)
    assert len({find_entry_id(page, name) for name in names}) == len(names)
    for name in (names[0], names[-1]):
        entry_id = find_entry_id(page, name)
        shown = page.read_shown(entry_id, within=page.find(entry_id))
        for part in (f"Story {name} · ended", promise(name), "Attempt 1: Sent back"):
            assert part in shown


@pytest.mark.parametrize("name", BOLD_LINES)
def test_an_opened_story_is_all_that_is_shown(busy_factory, name):
    """The sentence, the map, a table or another entry stays in view."""
    page = load_page(busy_factory)

    entry_id = find_entry_id(page, name)
    assert name in page.read_shown(entry_id, within=page.find(entry_id))
    assert shows_only(page, entry_id), page.read_shown(entry_id)


def test_an_opened_story_shows_its_bold_line_and_effort(busy_factory):
    """An entry in one of the parts lacks the bold line, or names no effort."""
    page = load_page(busy_factory)

    for name, line in BOLD_LINES.items():
        entry_id = find_entry_id(page, name)
        shown = page.list_shown(entry_id)
        bold = [found.read_text() for found in shown if found.tag in ("b", "strong")]
        assert line in bold, f"{name} shows only {bold} in bold"
        text = page.read_shown(entry_id)
        if name == "Anchor":
            assert says_it_lacks(text, "effort"), text
        else:
            assert EFFORT in text


def test_an_opened_story_keeps_everything_its_entry_shows(busy_factory):
    """Opening a story hides its steps, its commands or its pull request."""
    page = load_page(busy_factory)

    for name in BOLD_LINES:
        entry_id = find_entry_id(page, name)
        in_entry = set(page.find(entry_id).list_elements())
        assert in_entry & set(page.list_shown()) <= set(page.list_shown(entry_id))
    entry_id = find_entry_id(page, "Kettle")
    shown = page.list_shown(entry_id)
    [path] = [element for element in shown if element.is_path()]
    in_path = set(path.list_elements()) & set(shown)
    # The four steps before the demo and the demo itself.
    assert len([element for element in in_path if element.tag == "details"]) == 5
    assert PULL_REQUEST in [element.attributes.get("href") for element in shown]
    text = page.read_shown(entry_id)
    for part in ("Please try it", "Cents are cut off", "Numbers are added"):
        assert part in text
    assert re.search(r"factory approve j\d+ factory decline j\d+", text)


def test_back_to_the_map_leads_to_the_place_of_the_story(busy_factory):
    """The link goes to the top of the page, or to another story."""
    page = load_page(busy_factory)

    for name in BOLD_LINES:
        target = page.find(find_back_id(page, find_entry_id(page, name)))
        assert find_row(page, name) in [target, *page.list_ancestors(target)]


def test_the_whole_page_is_shown_when_no_story_is_opened(busy_factory):
    """A word is changed or missing, or going back leaves something hidden."""
    page = load_page(busy_factory)

    assert shorten(page) == " ".join(WHOLE_PAGE.split())
    back_id = find_back_id(page, find_entry_id(page, "Kettle"))
    assert page.read_shown(back_id) == page.read_shown()


def test_a_waiting_story_opens_with_what_does_not_match_git(busy_factory):
    """The link leads to the entry under Blocked, which has no commands."""
    page = load_page(busy_factory)

    entry_id = find_entry_id(page, "Kettle")
    assert find_part(page, page.find(entry_id)) == "Waiting on you"
    for mismatch in MISMATCHES:
        assert mismatch in page.read_shown(entry_id)


def test_no_copy_of_the_steps_is_added(busy_factory):
    """The opened story is a second, hidden copy of the entry."""
    page = load_page(busy_factory)

    find_entry_id(page, "Kettle")
    paths = [element for element in page.elements if element.is_path()]
    # One for each story, and one for each of the four mismatches. Ribbon is queued
    # and doesn't match, so it has no other entry. The last one is in the card.
    assert len(paths) == len(BOLD_LINES) - 1 + 2 * len(MISMATCHES) + 1


def test_all_content_stays_readable_in_an_old_browser(busy_factory):
    """A browser that can't hide the rest hides a part of the page."""
    page = load_page(busy_factory, is_old_browser=True)

    entry_id = find_entry_id(page, "Kettle")
    is_all_shown = set(page.list_shown()) <= set(page.list_shown(entry_id))
    # Styles that this browser knows may hide the rest here too.
    assert is_all_shown or shows_only(page, entry_id), page.read_shown(entry_id)


def test_a_reload_shows_the_same_story_after_it_moved_on(factory):
    """The id changes with the story's state or place, so a reload loses the story."""
    add(factory, "story", "Opener")
    story_id = add(factory, "story", "Kettle")
    entry_id = find_entry_id(load_page(factory), "Kettle")

    def check_the_same_story_opens():
        assert find_entry_id(load_page(factory), "Kettle") == entry_id

    end_story(factory)
    check_the_same_story_opens()
    record_mismatches(factory, story_id)
    check_the_same_story_opens()
    record_mismatches(factory)
    move_to(factory, "demo")
    finish_job(factory, "waiting_on_owner", stage_if_approved="merging")
    check_the_same_story_opens()
    record_mismatches(factory, story_id)
    check_the_same_story_opens()
    record_mismatches(factory)
    factory.answer(approved=True)
    ledger.claim_job(factory.runner, "test runner")
    check_the_same_story_opens()
    ledger.requeue_interrupted_jobs(factory.runner, "test runner")
    finish_job(factory, "blocked", stage_if_approved="merging")
    check_the_same_story_opens()
    factory.answer(approved=False)
    check_the_same_story_opens()
