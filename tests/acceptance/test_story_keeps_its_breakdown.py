"""An opened story shows all that the owner approved, in parts, and what it cost.

No browser runs here. The tests read the saved page by its own styles, as
styled_page.py explains. They expect:

- The heading of a part is an <h4>, <h5>, <h6> or <summary> that holds only the words
  from the story. An <h2> or <h3> would break the tests that find a story's entry.
- The parts follow each other in the page's source as they do on the screen.
- What can be opened is a <details>, which works without scripts.
- An amount follows its label, "Claude plan" or "Copilot", as it does in an attempt.

What home shows, and that no step is there twice, is checked in
test_story_opens_from_the_map.py. The space above a heading and the border of a card
are checked at the demo.
"""

import re
from dataclasses import dataclass

import pytest
from styled_page import StyledPage
from test_open_step import (
    LABELLED_AMOUNT,
    claim,
    do_next,
    finish,
    read_attempts,
    start_run,
)
from test_story_explains_itself import FIRST_CHOICE, NEW_BODY, OLD_BODY, SECOND_CHOICE
from test_story_opens_from_the_map import MISMATCHES, find_entry_id, record_mismatches
from test_story_path import Element, finish_job, move_to
from test_what_we_are_building import add, assert_once_in_order, promise

from factory import ledger
from factory.ledger import NextJob, Result
from factory.status_page import write_status_page

ASKS = "What needs your answer"
STUCK = "Why it is stuck"
SIMPLE = "In simple words"
CHANGE = "Before and after"
STEPS = "Steps"
CHOICES = "Choices"
WORKED = "You'll know it worked when"
PULL_REQUEST = "Pull request"
REST = "The rest of what you approved"
COST = "What it cost"
COST_SO_FAR = "What it cost so far"
TITLES = {ASKS, STUCK, SIMPLE, CHANGE, STEPS, CHOICES, WORKED, PULL_REQUEST, REST}
TITLES |= {COST, COST_SO_FAR}
HEADING_TAGS = {"h4", "h5", "h6", "summary"}

ADDRESS = "https://github.com/a/b/pull/1"
ABOUT_PULL_REQUEST = (
    "A pull request is the page on GitHub that shows everything that changed."
)
MERGED = "Merged means finished and part of your factory."
ENDED = "Ended without merging means it stopped before it became part of your factory."
OLDER = (
    "This story is older than the breakdown, so it has no simple words, choices or "
    "signs that it worked."
)
ABOUT_COST = (
    "The Claude plan amount is an estimate, not a bill. Copilot is charged. "
    "Planning is not included."
)
REASON = "Two sums differ"
PROBLEMS = ["Cents are cut off", "Refunds are missing"]
# The first sentence is the bold line, so only the whole text appears once.
OLD_STORY = OLD_BODY | {"after": "Sums are done for me. I only read them."}

ORDERS = {
    "running": [STEPS, SIMPLE, CHANGE, CHOICES, WORKED],
    "queued": [STEPS, SIMPLE, CHANGE, CHOICES, WORKED],
    "waiting at the demo": [WORKED, ASKS, SIMPLE, STEPS, CHOICES],
    "waiting": [ASKS, SIMPLE, CHANGE, STEPS, CHOICES, WORKED],
    "blocked": [STUCK, SIMPLE, CHANGE, STEPS, CHOICES, WORKED],
    "blocked at the demo": [STUCK, SIMPLE, CHANGE, STEPS, CHOICES, WORKED],
    "held back": [STUCK, SIMPLE, CHANGE, STEPS, CHOICES, WORKED],
    "merged": [SIMPLE, CHANGE, STEPS, CHOICES, WORKED, PULL_REQUEST],
    "ended": [SIMPLE, CHANGE, STEPS, CHOICES, WORKED, PULL_REQUEST],
}
FINISHED = {"merged": MERGED, "ended": ENDED}


@dataclass(frozen=True)
class OpenedStory:
    page: StyledPage
    entry: Element
    headings: list[Element]
    # The text below each heading, in the page's order. The top is under "".
    parts: dict[str, str]

    def read_text(self):
        return " ".join(" ".join(self.parts.values()).split())

    def list_openers(self):
        elements = self.entry.list_elements()
        shown = set(self.page.shown)
        return [e for e in elements if e.tag == "details" and e in shown]


def list_elements_in(element):
    return [child for child in element.children if isinstance(child, Element)]


def find_headings(entry, shown):
    named = [
        element
        for element in entry.list_elements()
        if element in shown
        and element.tag in HEADING_TAGS
        and element.read_text() in TITLES
    ]
    # A heading may stand inside the row that opens its part.
    return [e for e in named if not set(e.list_elements()[1:]) & set(named)]


def split_parts(entry, headings, shown):
    parts = [("", [])]

    def walk(element):
        if element in headings:
            parts.append((element.read_text(), []))
            return
        for child in element.children:
            if isinstance(child, str):
                parts[-1][1].append(child)
            elif child in shown:
                walk(child)

    walk(entry)
    titles = [title for title, _ in parts]
    assert len(set(titles)) == len(titles), f"A heading is there twice: {titles}"
    return {title: " ".join(" ".join(texts).split()) for title, texts in parts}


def open_story(factory, name="Kettle"):
    write_status_page(factory.runner, factory.config.status_page)
    source = factory.config.status_page.read_text().replace("’", "'")
    entry_id = find_entry_id(StyledPage(source), name)
    page = StyledPage(source, entry_id)
    entry, shown = page.find(entry_id), set(page.shown)
    headings = find_headings(entry, shown)
    return OpenedStory(page, entry, headings, split_parts(entry, headings, shown))


def list_titles(opened):
    return [title for title in opened.parts if title]


def read_part(opened, title):
    assert title in opened.parts, f"No heading {title!r}, only {list_titles(opened)}"
    return opened.parts[title]


def stop(factory, result, stage_if_declined=None, evidence=None):
    outcome = Result(
        result,
        REASON,
        evidence={"problems": PROBLEMS} | (evidence or {}),
        stage_if_approved="building",
        stage_if_declined=stage_if_declined,
    )
    ledger.record_result(factory.runner, claim(factory), outcome, run_id=None)


def describe_demo(body):
    """What the demo step records, as in src/factory/stages.py."""
    return {
        "before": body["before"],
        "after": body["after"],
        "pull_request": ADDRESS,
    }


def pass_demo(factory, body):
    move_to(factory, "demo")
    outcome = Result(
        "passed",
        "Because",
        evidence=describe_demo(body),
        next_job=NextJob("merging", 0),
    )
    ledger.record_result(factory.runner, claim(factory), outcome, run_id=None)


def bring_into(factory, state, story_id, body):
    """Take a story that was just approved to the state it should be opened in."""
    if state == "running":
        move_to(factory, "building")
        claim(factory)
    elif state == "queued":
        move_to(factory, "building")
    elif state == "waiting at the demo":
        move_to(factory, "demo")
        stop(factory, "waiting_on_owner", "building", describe_demo(body))
    elif state == "waiting":
        move_to(factory, "test_writing")
        stop(factory, "waiting_on_owner")
    elif state == "held back":
        move_to(factory, "building")
        record_mismatches(factory, story_id)
    else:
        bring_past_demo(factory, state, body)


def bring_past_demo(factory, state, body):
    if state == "blocked at the demo":
        move_to(factory, "demo")
        stop(factory, "blocked", evidence={"pull_request": ADDRESS})
        return
    pass_demo(factory, body)
    if state == "merged":
        finish_job(factory, "passed", next_job=NextJob("architecture_record", 0))
        finish_job(factory, "passed")
        return
    stop(factory, "blocked")
    if state == "ended":
        factory.answer(approved=False)


@pytest.fixture
def open_in(factory):
    """Approve a story, bring it into a state and open it."""

    def open_one(state, body=None):
        body = body or NEW_BODY | {"outcome": promise("Kettle")}
        effort_id = add(factory, "epic", "Lantern")
        story_id = add(factory, "story", "Kettle", effort_id, body)
        bring_into(factory, state, story_id, body)
        return open_story(factory)

    return open_one


def name_end(state):
    return [REST, COST if state in FINISHED else COST_SO_FAR]


@pytest.mark.parametrize("state", ORDERS)
def test_the_parts_stand_in_the_order_for_the_storys_state(open_in, state):
    """What the owner needs first is far down, or a part is missing."""
    opened = open_in(state)

    assert list_titles(opened) == ORDERS[state] + name_end(state)


@pytest.mark.parametrize("state", ORDERS)
def test_every_approved_text_is_shown_once_under_its_heading(open_in, state):
    """A text is under another heading, is left out, or is there a second time."""
    opened = open_in(state)

    choices = [*FIRST_CHOICE.values(), *SECOND_CHOICE.values()]
    expected = {
        SIMPLE: [NEW_BODY["explanation"]],
        ASKS if state == "waiting at the demo" else CHANGE: [
            NEW_BODY["before"],
            NEW_BODY["after"],
        ],
        CHOICES: choices,
        WORKED: NEW_BODY["worked_when"],
        REST: [
            NEW_BODY["why_now"],
            *NEW_BODY["unsure_about"],
            *NEW_BODY["criteria"],
        ],
    }
    whole = opened.read_text()
    for title, texts in expected.items():
        assert_once_in_order(read_part(opened, title), texts)
        for text in texts:
            assert whole.count(text) == 1, f"{text!r} is shown more than once"
    assert OLDER not in whole


@pytest.mark.parametrize("state", ["running", "waiting", "merged", "ended"])
def test_the_top_says_what_a_finished_story_means(open_in, state):
    """The top changes, or a story that ended is explained as merged."""
    opened = open_in(state)

    assert opened.headings, "The opened story has no parts"
    top = opened.parts[""]
    start = rf"Story Kettle · .* Back to the map {promise('Kettle')} Effort: Lantern\b"
    assert re.match(start, top), top
    whole = opened.read_text()
    for line in (MERGED, ENDED):
        is_expected = FINISHED.get(state) == line
        assert (line in top) == is_expected, top
        assert whole.count(line) == int(is_expected)


@pytest.mark.parametrize(
    ("state", "title"),
    [
        ("waiting at the demo", ASKS),
        ("waiting", ASKS),
        ("blocked", STUCK),
        ("blocked at the demo", STUCK),
    ],
)
def test_the_question_holds_all_that_is_needed_to_answer(open_in, state, title):
    """The reason, a problem, the link or a command is in another part."""
    opened = open_in(state)

    question = read_part(opened, title)
    for text in (REASON, *PROBLEMS):
        assert text in question
    assert re.search(r"factory approve j\d+ factory decline j\d+ \"reason\"", question)
    assert opened.read_text().count("factory approve") == 1
    has_link = "demo" in state
    assert (ABOUT_PULL_REQUEST in question) == has_link
    assert count_links(opened) == int(has_link)


def count_links(opened):
    links = [e.attributes.get("href") for e in opened.entry.list_elements()]
    return links.count(ADDRESS)


def test_a_story_that_is_held_back_shows_every_mismatch_as_the_reason(open_in):
    """A mismatch stands at the top or below the steps, away from the heading."""
    opened = open_in("held back")

    question = read_part(opened, STUCK)
    for mismatch in MISMATCHES:
        assert mismatch in question
        assert opened.read_text().count(mismatch) == 1
    assert "factory approve" not in question


def test_a_finished_story_explains_its_pull_request(open_in):
    """The link or the line that says what a pull request is stands elsewhere."""
    opened = open_in("merged")

    assert ABOUT_PULL_REQUEST in read_part(opened, PULL_REQUEST)
    assert opened.read_text().count(ABOUT_PULL_REQUEST) == 1
    assert count_links(opened) == 1


def test_each_choice_has_its_own_card_with_a_closed_alternative(open_in):
    """Two choices share a card, or the alternative is in view before it is opened."""
    opened = open_in("running")

    alternatives = [
        opener
        for opener in opened.list_openers()
        if list_elements_in(opener)[0].read_text() == "The alternative"
    ]
    assert len(alternatives) == 2, "Not every choice has an alternative to open"
    for opener, choice, other in zip(
        alternatives,
        (FIRST_CHOICE, SECOND_CHOICE),
        (SECOND_CHOICE, FIRST_CHOICE),
        strict=True,
    ):
        inside = opener.read_text()
        assert_once_in_order(
            inside, [choice["alternative"], choice["alternative_means"]]
        )
        # The card is the largest element around it without the other choice.
        around = opened.page.list_ancestors(opener)
        card = [e for e in around if other["question"] not in e.read_text()][-1]
        in_view = [choice["question"], choice["pick"], choice["pick_means"]]
        assert_once_in_order(card.read_text(), [*in_view, choice["alternative"]])
        assert not [text for text in in_view if text in inside]


def test_a_story_without_choices_says_so(open_in):
    """The part is left out, or is an empty heading."""
    opened = open_in("running", NEW_BODY | {"choices": []})

    assert read_part(opened, CHOICES) == "No choices to make"


def find_rest(opened):
    """Return what opens to the rest: neither a step nor an alternative."""
    [path] = [e for e in opened.entry.list_elements() if e.is_path()]
    others = [
        opener
        for opener in opened.list_openers()
        if opener not in path.list_elements()
        and list_elements_in(opener)[0].read_text() != "The alternative"
    ]
    assert len(others) == 1, f"{len(others)} other things open, not only the rest"
    return others[0]


@pytest.mark.parametrize(("demoable", "answer"), [(True, "Yes"), (False, "No")])
def test_the_rest_of_what_was_approved_is_closed(open_in, demoable, answer):
    """The precise part is in view at once, or lacks something that was approved."""
    opened = open_in("running", NEW_BODY | {"demoable": demoable})

    rest = find_rest(opened).read_text()
    in_order = [
        NEW_BODY["why_now"],
        *NEW_BODY["unsure_about"],
        "see the difference",
        *NEW_BODY["criteria"],
    ]
    assert_once_in_order(rest, in_order)
    assert re.search(rf"see the difference\W+{answer}\b", rest), rest
    for text in in_order:
        assert opened.read_text().count(text) == 1, f"{text!r} is also in view"


@pytest.mark.parametrize(
    ("state", "order"),
    [
        ("running", [STEPS, CHANGE]),
        ("waiting at the demo", [ASKS, STEPS]),
        ("blocked", [STUCK, CHANGE, STEPS]),
        ("merged", [CHANGE, STEPS, PULL_REQUEST]),
    ],
)
def test_an_older_story_has_one_line_for_what_it_lacks(open_in, state, order):
    """An old story breaks the page, or has headings with nothing below them."""
    opened = open_in(state, OLD_STORY)

    assert list_titles(opened) == order + name_end(state)
    whole = opened.read_text()
    assert whole.count(OLDER) == 1
    change = read_part(opened, CHANGE if CHANGE in order else ASKS)
    assert_once_in_order(change, [OLD_STORY["before"], OLD_STORY["after"]])
    for text in (OLD_STORY["before"], OLD_STORY["after"]):
        assert whole.count(text) == 1
    rest = find_rest(opened).read_text()
    assert_once_in_order(rest, OLD_STORY["criteria"])
    assert re.search(r"see the difference\W+Yes\b", rest), rest
    assert not re.search(r"why now|unsure", rest, re.IGNORECASE), rest


def spend(factory, story_id, job_id, outcome, billing, **cost):
    run_id = start_run(factory, story_id, job_id, billing, **cost)
    if outcome:
        ledger.finish_run(factory.runner, run_id, outcome)
    return run_id


def spend_on_planning(factory, workstream_id):
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.runner, "agent", "planner"),
        subject_id=workstream_id,
        stage="planning",
        tool="stand-in",
        model="none",
        billing="subscription",
    )
    usage = ledger.Usage(estimated_cost_usd=5)
    ledger.record_usage(factory.runner, run_id, usage)


def assert_cost(opened, title, plan, copilot):
    cost = read_part(opened, title)
    assert ABOUT_COST in cost
    amounts = cost.replace(ABOUT_COST, "")
    assert dict(LABELLED_AMOUNT.findall(amounts)) == {
        "Claude plan": plan,
        "Copilot": copilot,
    }
    assert amounts.count("$") == 2, f"There is another amount in: {amounts}"


def test_the_cost_of_a_story_counts_every_run_of_that_story(factory):
    """A killed, unfinished or earlier run is left out, or planning is added."""
    workstream_id = ledger.register_entity(factory.owner, "workstream", "Factory")
    spend_on_planning(factory, workstream_id)
    other_id = add(factory, "story", "Violin", workstream_id)
    move_to(factory, "building")
    spend(factory, other_id, claim(factory), None, "subscription", estimated_cost_usd=7)
    story_id = add(factory, "story", "Kettle", workstream_id)
    move_to(factory, "building")

    first_id = claim(factory)
    plan, copilot = "subscription", "token_billed"
    spend(factory, story_id, first_id, "killed", plan, estimated_cost_usd="0.10")
    spend(factory, story_id, first_id, "succeeded", plan, estimated_cost_usd="0.20")
    spend(factory, story_id, first_id, "failed", copilot, charged_cost_usd="0.05")
    finish(factory, first_id, "failed", next_job=NextJob("building", 1))
    second_id = claim(factory)
    spend(factory, story_id, second_id, "succeeded", copilot, charged_cost_usd="0.11")
    run_id = spend(factory, story_id, second_id, None, plan, estimated_cost_usd="0.42")
    assert_cost(open_story(factory), COST_SO_FAR, plan="0.72", copilot="0.16")

    ledger.finish_run(factory.runner, run_id, "succeeded")
    finish(factory, second_id, "blocked", stage_if_approved="building")
    factory.answer(approved=False)
    assert_cost(open_story(factory), COST, plan="0.72", copilot="0.16")


@pytest.mark.parametrize("state", ["running", "merged"])
def test_a_story_without_any_cost_says_so(open_in, state):
    """The part is empty, or shows an amount that nobody recorded."""
    opened = open_in(state)

    cost = read_part(opened, name_end(state)[-1])
    assert "No cost recorded" in cost
    assert "$" not in cost


def test_the_cost_of_an_attempt_is_its_last_line(factory):
    """The cost still stands ahead of the result, or before the owner's answer."""
    story_id = add(factory, "story", "Kettle")
    move_to(factory, "building")
    do_next(factory, "failed", "Unclear", next_job=NextJob("building", 1))
    job_id = claim(factory)
    spend(factory, story_id, job_id, "failed", "token_billed", charged_cost_usd="0.16")
    run_id = spend(
        factory, story_id, job_id, "succeeded", "subscription", estimated_cost_usd="0.4"
    )
    outcome = Result(
        "waiting_on_owner",
        REASON,
        evidence={"problems": PROBLEMS},
        explanation="I kept it small.",
        stage_if_approved="building",
    )
    ledger.record_result(factory.runner, job_id, outcome, run_id=run_id)
    factory.answer(approved=True, reason="Go on")

    first, second = read_attempts(factory, "building", "Kettle")
    assert re.fullmatch(r": Sent back · \d+ s Unclear No cost recorded", first.strip())
    amounts = r"Claude plan \(est\.\) \$0\.40\W+Copilot \(charged\) \$0\.16"
    expected = (
        rf": Asked you · fix round 1 · \d+ s {REASON} {' '.join(PROBLEMS)} "
        rf"The lead's explanation: I kept it small\. You approved: Go on {amounts}"
    )
    assert re.fullmatch(expected, second.strip()), second

    opened = open_story(factory)
    page = opened.page
    [title] = [e for e in page.elements if e.tag == "h3" and e in page.shown]
    [path] = [e for e in opened.entry.list_elements() if e.is_path()]
    for line in ("No cost recorded", amounts):
        for holder in page.find_holders(line, within=path)[0]:
            assert page.read_font_size(holder) == 14
            grey, normal = page.read_text_color(holder), page.read_text_color(title)
            assert grey != normal, "The cost has the color of the other text"


@pytest.mark.parametrize("state", ["waiting at the demo", "held back", "merged"])
def test_a_heading_of_a_part_has_20_px_and_no_band(open_in, state):
    """The headings of the parts look like a step, a section or the title."""
    opened = open_in(state)

    page = opened.page
    assert opened.headings, "The opened story has no parts"
    for heading in opened.headings:
        title = heading.read_text()
        [words, *_] = page.find_holders(re.escape(title), within=heading)
        assert {page.read_font_size(holder) for holder in words} == {20}, title
        around = page.read_background_color(page.parents[heading])
        assert page.read_background_color(heading) == around, f"{title} has a band"
        assert page.read(heading, "position") != "sticky", f"{title} stays in view"


def test_the_simple_words_stand_in_a_grey_box(open_in):
    """The simple words look like the rest of the story."""
    opened = open_in("running")

    read_part(opened, SIMPLE)
    page = opened.page
    [words] = page.find_holders(re.escape(NEW_BODY["explanation"]), opened.entry)
    box = page.read_background_color(words[0])
    assert box != page.read_background_color(opened.entry), "There is no box"
    assert max(box) - min(box) < 24, f"The box is not grey: {box}"


def test_everything_that_opens_starts_closed_and_is_easy_to_tap(open_in):
    """A part is open at once, too low for a thumb, or closed by a reload."""
    opened = open_in("waiting at the demo")

    openers = opened.list_openers()
    # Five steps, two alternatives and the rest.
    assert len(openers) == 8
    for opener in openers:
        assert "open" not in opener.attributes
        row = list_elements_in(opener)[0]
        assert row.tag == "summary"
        assert opened.page.read_least_height(row) >= 56, row.read_text()
    [script] = [e for e in opened.page.elements if e.tag == "script"]
    # The script must look for anything that is open, not only for steps.
    assert re.search(r"[\"'`]details\[open\]", " ".join(script.children))
