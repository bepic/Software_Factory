"""The top of the page says whether the factory ran well, and what broke.

health_card.py says how these tests read the card. finished_stories.py takes stories to
their end. That tapping works in a real browser is checked at the demo.
"""

import re

import pytest
from finished_stories import (
    AT_COST_LIMIT,
    AT_TIME_LIMIT,
    GOOD_RUN,
    NO_ANSWER,
    Run,
    add_blocked,
    add_finished,
    attempt,
    hit_claude_limit,
    interrupt,
    pass_until,
    send_build_back,
)
from health_card import (
    FOLD,
    TITLE,
    find_card,
    find_fold,
    list_boxes,
    list_shown_descriptions,
    load_page,
    load_source,
    read_card,
    read_description,
    read_fold,
)
from project import WRITE_CODE
from styled_page import StyledPage, measure_contrast
from test_open_step import INLINE_TAGS
from test_story_explains_itself import TIME
from test_story_opens_from_the_map import shows_only
from test_story_path import STEPS, add_story

from factory import ledger
from factory.ledger import NextJob

NEWEST = "No story has finished since then."
QUIET = "It ran without trouble."
NO_FIX_ROUNDS_LEFT = "Unclear. No fix rounds are left. Approve to try again."
ALL_QUIET = dict.fromkeys(STEPS.values(), "no trouble")
SMALLEST_BOX = 44
SIDE_BY_SIDE = ("flex", "inline-flex", "grid", "inline-grid")


def add_row(factory, *troubles):
    """Finish one story after the other, and say which ones have trouble."""
    for letter, has_trouble in zip("ABCDEF", troubles, strict=False):
        add_finished(factory, f"Story {letter}", has_trouble)


def list_names(page):
    return [re.search(r"Story \w+", box.label)[0] for box in list_boxes(page)]


def test_the_card_follows_the_sentence_once_a_story_has_finished(factory):
    """The card is empty before a story has finished, or stands somewhere else."""
    add_story(factory, "Kettle")
    assert TITLE not in load_page(factory).read_shown()

    pass_until(factory)
    shown = load_page(factory).read_shown()
    sentence = r"Nothing is running\. Nothing waits for you\."
    start = rf"Factory status Written {TIME} {sentence} {TITLE} ✓ Healthy .*{FOLD}"
    assert re.match(start, shown), shown[:500]


def test_the_real_last_five_stories_read_as_in_the_example(factory):
    """A sentence, the cost or the order of the approved example is different.

    The example in the story is the owner's real data.
    """
    add_finished(factory, "Older story")
    name = "A restart or sleep loses nothing"
    add_story(factory, name)
    for reason in (AT_COST_LIMIT, AT_TIME_LIMIT):
        pass_until(factory, "reviewing")
        stopped = Run("killed", reason, charge="1.92")
        again = {"stage_if_approved": "reviewing"}
        attempt(factory, "blocked", stopped, reason=reason, **again)
        factory.answer(approved=True)
    pass_until(factory)
    for letter in "CDE":
        add_finished(factory, f"Story {letter}")

    page = load_page(factory)
    healthy = f"{TITLE} ✓ Healthy 4 of your last 5 stories ran without trouble. "
    assert read_card(page).startswith(healthy), read_card(page)
    assert "blocked" not in read_card(page)
    assert [box.mark for box in list_boxes(page)] == ["✓", "!", "✓", "✓", "✓"]
    assert read_description(page, 1) == (
        f"{name} Broke at: Review. "
        "The reviewer reached its cost limit and was stopped. "
        "The reviewer reached its time limit and was stopped. "
        "Extra cost: $3.84 on Copilot. "
        "Since then: all 3 stories ran without trouble. Open this story"
    )
    # Two attempts of one story are one story.
    assert read_fold(page) == ALL_QUIET | {"Review": "! 1 story"}


def test_a_bad_day_reads_as_in_the_example(factory):
    """The newest trouble or the blocked thing is missing, or a fix round is free."""
    add_row(factory, False, True, False, False)
    add_finished(factory, "Add numbers", has_trouble=True)
    add_blocked(factory, "Stuck")

    page = load_page(factory)
    start = (
        f"{TITLE} ! Needs a look 3 of your last 5 stories ran without trouble. "
        "1 thing is blocked now. "
    )
    assert read_card(page).startswith(start), read_card(page)
    # The build and the review of the fix round cost $0.50 each.
    assert read_description(page) == (
        "Add numbers Broke at: Build. "
        "The factory didn't accept the work, so it went back to the lead. "
        "Extra cost: about $1.00 of your Claude plan (estimate). "
        f"{NEWEST} Open this story"
    )
    assert read_fold(page) == ALL_QUIET | {"Build": "! 2 stories"}


def test_the_five_stories_that_finished_last_count(factory):
    """The order is that of approval, an unmerged story is left out, or a sixth in."""
    add_story(factory, "Story late")
    again = {"stage_if_approved": "architecture_check"}
    attempt(factory, "waiting_on_owner", GOOD_RUN, **again)
    late_job = factory.list_jobs()[-1]["id"]
    add_row(factory, True, True, False, False, False)
    ledger.answer_job(factory.owner, late_job, factory.person_id, False, "Not now")

    page = load_page(factory)
    # Story A also had trouble, but five others finished after it.
    names = ["Story B", "Story C", "Story D", "Story E", "Story late"]
    assert list_names(page) == names
    assert [box.has_trouble() for box in list_boxes(page)] == [True] + [False] * 4
    assert "✓ Healthy 4 of your last 5 stories" in read_card(page)


@pytest.mark.parametrize(
    ("troubles", "start"),
    [
        ([False] * 3, "✓ Healthy 3 of your last 3 stories ran without trouble."),
        ([True, False], "✓ Healthy 1 of your last 2 stories ran without trouble."),
        ([True, True], "! Needs a look 0 of your last 2 stories ran without trouble."),
    ],
    ids=["none", "one", "two"],
)
def test_one_story_with_trouble_is_still_healthy(factory, troubles, start):
    """One story with trouble already needs a look, or two don't."""
    add_row(factory, *troubles)

    assert read_card(load_page(factory)).startswith(f"{TITLE} {start} ")


def test_everything_blocked_counts_and_the_link_leads_there(factory):
    """A mismatch with git is left out, or the link hides or opens something."""
    add_row(factory, False, False)
    add_blocked(factory, "Stuck")
    stray = {"story_id": None, "detail": "Branch story-9 belongs to no story"}
    ledger.record_drift(factory.runner, [stray])

    page = load_page(factory)
    assert "! Needs a look 2 of your last 2 stories" in read_card(page)
    assert "Nothing waits for you. 2 things are blocked. " in page.read_shown()
    links = [e for e in find_card(page).list_elements() if e.tag == "a"]
    links = [link for link in links if "blocked now" in link.read_text()]
    assert len(links) == 1, "What is blocked is no link"
    assert re.search(r"\b2 things? (is|are) blocked now", links[0].read_text())
    target_id = links[0].attributes["href"].removeprefix("#")
    target = page.find(target_id)
    assert target.read_text().startswith("Blocked")
    # The heading itself, or the section that starts with it.
    around = [target, *page.list_ancestors(target)]
    assert any(e.read_text().startswith("Blocked What is stuck") for e in around)
    assert page.read_shown(target_id) == page.read_shown()


def stop_agent(factory, stage, limit, next_job=None):
    """Stop the agent at its own limit. Only a writing step has a fix round for it."""
    run = Run("killed", limit, estimate="0.20")
    if next_job:
        attempt(factory, "failed", run, reason=limit, next_job=next_job)
    else:
        attempt(factory, "blocked", run, reason=limit, stage_if_approved=stage)
        factory.answer(approved=True)


def use_up_fix_rounds(factory):
    again = {"stage_if_approved": "building"}
    reason = NO_FIX_ROUNDS_LEFT
    attempt(factory, "waiting_on_owner", GOOD_RUN, reason=reason, **again)
    factory.answer(approved=True)


def answer_badly_once(factory):
    unusable = Run("failed", "Unknown answer: {}", estimate="0.20")
    next_job = NextJob("test_writing", 0)
    attempt(factory, "passed", unusable, GOOD_RUN, next_job=next_job)


def answer_badly_twice(factory):
    unusable = Run("failed", NO_ANSWER, estimate="0.20")
    again = {"stage_if_approved": "reviewing"}
    attempt(factory, "blocked", unusable, unusable, reason=NO_ANSWER, **again)
    factory.answer(approved=True)


def get_stuck(factory):
    attempt(factory, "blocked", stage_if_approved="merging")
    factory.answer(approved=True)


# The step, what happens there, and the sentence for it.
TROUBLES = {
    "cost limit": (
        "building",
        lambda f: stop_agent(f, "building", AT_COST_LIMIT, NextJob("building", 1)),
        "The lead reached its cost limit and was stopped.",
    ),
    "time limit": (
        "test_writing",
        lambda f: stop_agent(
            f, "test_writing", AT_TIME_LIMIT, NextJob("test_writing", 1)
        ),
        "The test writer reached its time limit and was stopped.",
    ),
    "limit without a fix round": (
        "architecture_check",
        lambda f: stop_agent(f, "architecture_check", AT_TIME_LIMIT),
        "The architect reached its time limit and was stopped.",
    ),
    "tests sent back": (
        "test_writing",
        lambda f: attempt(f, "failed", GOOD_RUN, next_job=NextJob("test_writing", 1)),
        "The factory didn't accept the tests, so they went back to the test writer.",
    ),
    "review sent back": (
        "reviewing",
        send_build_back,
        "The reviewer found something to fix, so it went back to the lead.",
    ),
    "failed check on GitHub": (
        "demo",
        lambda f: attempt(f, "failed", next_job=NextJob("building", 1)),
        "A check on GitHub failed, so it went back to the lead.",
    ),
    "no fix rounds left": (
        "reviewing",
        use_up_fix_rounds,
        "The reviewer found something to fix, but no fix rounds were left, so the "
        "factory asked you.",
    ),
    "one unusable answer": (
        "architecture_check",
        answer_badly_once,
        "The factory couldn't use the architect's work.",
    ),
    "two unusable answers": (
        "reviewing",
        answer_badly_twice,
        "The factory couldn't use the reviewer's work.",
    ),
    "interruption": (
        "building",
        lambda f: interrupt(f, Run(estimate="0.20")),
        "The step was interrupted and started again.",
    ),
    "blocked step": (
        "merging",
        get_stuck,
        "The step got stuck and waited for you.",
    ),
}


@pytest.mark.parametrize("kind", TROUBLES)
def test_each_kind_of_trouble_is_told_in_one_sentence(factory, kind):
    """A kind of trouble is missed, told twice, or blamed on another step or agent."""
    stage, make_trouble, sentence = TROUBLES[kind]
    add_story(factory, "Kettle")
    pass_until(factory, stage)
    make_trouble(factory)
    pass_until(factory)

    page = load_page(factory)
    [box] = list_boxes(page)
    assert box.has_trouble()
    assert box.mark == "!"
    start = f"Kettle Broke at: {STEPS[stage]}. {sentence} Extra cost: "
    assert read_description(page).startswith(start), read_description(page)
    assert read_fold(page) == ALL_QUIET | {STEPS[stage]: "! 1 story"}


def test_every_step_with_trouble_is_named_once(factory):
    """Only the first or the last step with trouble is named, or one twice."""
    add_story(factory, "Kettle")
    pass_until(factory, "building")
    send_build_back(factory)
    attempt(factory, "failed", GOOD_RUN, next_job=NextJob("building", 2))
    pass_until(factory, "reviewing")
    answer_badly_twice(factory)
    pass_until(factory)

    text = read_description(load_page(factory))
    sent_back = "The factory didn't accept the work, so it went back to the lead."
    unusable = "The factory couldn't use the reviewer's work."
    pattern = rf"Kettle Broke at: (.*?)\. {sent_back} {sent_back} {unusable} Extra"
    found = re.match(pattern, text)
    assert found, text
    named = [name for name in STEPS.values() for _ in re.findall(name, found[1])]
    assert named == ["Build", "Review"]


def ask_about_size(factory, answer="Approved"):
    pass_until(factory, "building")
    evidence = {"asked_about_size": True}
    again = {"stage_if_approved": "reviewing"}
    attempt(factory, "waiting_on_owner", GOOD_RUN, evidence=evidence, **again)
    factory.answer(approved=True, reason=answer)


def ask_for_change(factory):
    ask_about_size(factory, "Change before the review: Use blue")
    # The factory hands the change to the lead this way. No reviewer has run.
    evidence = {"change_handed_over": True}
    attempt(factory, "failed", evidence=evidence, next_job=NextJob("building", 0))


def answer_demo(factory, approved):
    pass_until(factory, "demo")
    answers = {"stage_if_approved": "merging", "stage_if_declined": "building"}
    attempt(factory, "waiting_on_owner", **answers)
    factory.answer(approved)


def ask_question(factory):
    pass_until(factory, "reviewing")
    attempt(factory, "waiting_on_owner", GOOD_RUN, stage_if_approved="reviewing")
    factory.answer(approved=True)


def wait_for_claude(factory):
    pass_until(factory, "building")
    hit_claude_limit(factory, Run(estimate="0.20"))


NO_TROUBLES = {
    "question about size": ask_about_size,
    "change asked for": ask_for_change,
    "demo approved": lambda factory: answer_demo(factory, approved=True),
    "demo declined": lambda factory: answer_demo(factory, approved=False),
    "question of an agent": ask_question,
    "wait for a Claude limit": wait_for_claude,
}


@pytest.mark.parametrize("kind", NO_TROUBLES)
def test_what_the_owner_decides_or_claude_limits_is_no_trouble(factory, kind):
    """The owner's own answer or a wait for Claude looks like a failure."""
    add_story(factory, "Kettle")
    NO_TROUBLES[kind](factory)
    pass_until(factory)

    page = load_page(factory)
    [box] = list_boxes(page)
    assert not box.has_trouble()
    assert box.mark == "✓"
    assert "Kettle" in box.label
    assert read_description(page) == f"Kettle {QUIET}"
    assert read_fold(page) == ALL_QUIET


def test_a_stopped_agent_is_recognized_in_a_real_run(story):
    """The card looks for other words than the factory records for a limit."""
    spent = {"input_tokens": 9, "estimated_cost_usd": 1.5}
    script = {
        "building": [{"say": [{"usage": spent}], "sleep": 60}, WRITE_CODE],
        "reviewing": [{"say": [], "sleep": 60}],
    }
    story.change_agent("reviewer", time_limit_seconds=3)
    story.run(**script)
    assert story.list_stages()[-1] == ("reviewing", 1, "blocked")
    story.answer(approved=True)
    story.change_agent("reviewer", time_limit_seconds=30)
    story.run(**script)
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")

    # The other agents of the fix round reported no cost.
    assert (
        "The lead reached its cost limit and was stopped. "
        "The reviewer reached its time limit and was stopped. "
        "Extra cost: about $1.50 of your Claude plan (estimate). "
        f"The real amount is higher. {NEWEST}"
    ) in read_description(load_page(story))


def read_extra_cost(factory):
    text = read_description(load_page(factory))
    found = re.search(rf"Extra cost: (.*) {re.escape(NEWEST)}", text)
    assert found, text
    return found[1]


def test_extra_cost_keeps_both_kinds_apart(factory):
    """The kinds are added up, or a wait or the normal work counts as extra."""
    add_story(factory, "Kettle")
    pass_until(factory, "building")
    interrupt(factory, Run(estimate="0.40"))
    hit_claude_limit(factory, Run(estimate="0.90"))
    pass_until(factory, "reviewing")
    stopped = Run("killed", AT_COST_LIMIT, charge="1.25")
    attempt(factory, "blocked", stopped, stage_if_approved="reviewing")
    factory.answer(approved=True)
    pass_until(factory)

    cost = read_extra_cost(factory)
    assert "$1.25 on Copilot." in cost
    assert "bout $0.40 of your Claude plan (estimate)." in cost
    assert sorted(re.findall(r"\$(\d+\.\d+)", cost)) == ["0.40", "1.25"]
    assert "higher" not in cost


@pytest.mark.parametrize(
    ("estimates", "expected"),
    [
        (
            ["0.30", None],
            "about $0.30 of your Claude plan (estimate). The real amount is higher.",
        ),
        ([None], "not recorded."),
        ([], "none."),
    ],
    ids=["one amount missing", "none recorded", "no agent ran again"],
)
def test_a_missing_cost_is_not_hidden(factory, estimates, expected):
    """A missing amount looks like $0.00, or like the whole cost."""
    add_story(factory, "Kettle")
    pass_until(factory, "building")
    for estimate in estimates:
        interrupt(factory, Run(estimate=estimate))
    if not estimates:
        pass_until(factory, "merging")
        get_stuck(factory)
    pass_until(factory)

    assert read_extra_cost(factory) == expected


@pytest.mark.parametrize(
    ("later", "expected"),
    [
        ([False, True, False], "2 of 3 stories ran without trouble"),
        ([True, True, True], "all 3 stories had trouble"),
        ([False], "the one story after it ran without trouble"),
        ([True], "the one story after it had trouble"),
    ],
    ids=["some", "all with trouble", "one without", "one with"],
)
def test_since_then_counts_only_later_stories(factory, later, expected):
    """The story itself or an earlier one is counted, or trouble counts as none."""
    add_row(factory, False, True, *later)

    text = read_description(load_page(factory), 1)
    assert text.endswith(f" Since then: {expected}. Open this story"), text


def test_a_tap_shows_only_the_description_of_that_story(factory):
    """Two descriptions are shown at once, or a tap changes the rest of the page."""
    add_row(factory, True, False, True, False, False)

    page = load_page(factory)
    boxes = list_boxes(page)
    names = [f"Story {letter}" for letter in "ABCDE"]
    assert list_names(page) == names
    assert [box.has_trouble() for box in boxes] == [True, False, True, False, False]
    ids = [box.description_id for box in boxes]
    # The newest story with trouble is the third one.
    assert list_shown_descriptions(page) == [ids[2]]
    described = {e for found in ids for e in page.find(found).list_elements()}
    home = [e for e in page.list_shown() if e not in described]
    for name, opened_id in zip(names, ids, strict=True):
        assert list_shown_descriptions(page, opened_id) == [opened_id]
        shown = page.list_shown(opened_id)
        assert [e for e in shown if e not in described] == home
        assert page.find(opened_id).read_text().startswith(name)


def test_no_description_is_shown_without_trouble(factory):
    """A story without trouble is described before anyone asks for it."""
    add_row(factory, False, False)

    assert list_shown_descriptions(load_page(factory)) == []


def test_a_browser_that_cannot_hide_descriptions_shows_all(factory):
    """A browser without :has() hides the description that was tapped."""
    add_row(factory, True, False, True)

    page = load_page(factory, is_old_browser=True)
    ids = [box.description_id for box in list_boxes(page)]
    assert list_shown_descriptions(page) in (ids, ids[2:])
    for opened_id in ids:
        assert list_shown_descriptions(page, opened_id) in (ids, [opened_id])


def test_the_link_opens_the_story_and_hides_the_card(factory):
    """The link leads to another story, or the card stays above the opened one."""
    add_row(factory, True, True)

    page = load_page(factory)
    for box, name in zip(list_boxes(page), ["Story A", "Story B"], strict=True):
        inside = page.find(box.description_id).list_elements()
        [link] = [element for element in inside if element.tag == "a"]
        assert link.read_text() == "Open this story"
        entry_id = link.attributes["href"].removeprefix("#")
        headings = [e for e in page.find(entry_id).list_elements() if e.tag == "h3"]
        assert [name in heading.read_text() for heading in headings] == [True]
        assert shows_only(page, entry_id), page.read_shown(entry_id)


def test_an_update_keeps_the_same_description(factory):
    """An open description stops the update, or another story's is shown after it."""
    add_row(factory, False, True, False)
    page = load_page(factory)
    opened_id = list_boxes(page)[0].description_id
    # The script waits only while a <details> element is open.
    around = page.list_ancestors(page.find(opened_id))
    assert "details" not in [element.tag for element in around]

    add_finished(factory, "Story D", has_trouble=True)
    page = load_page(factory)
    assert list_shown_descriptions(page, opened_id) == [opened_id]
    assert page.find(opened_id).read_text() == f"Story A {QUIET}"


def test_the_fold_is_closed_at_first(factory):
    """The fold is open when the page loads, so the page never updates."""
    add_row(factory, True)

    fold = find_fold(load_page(factory))
    assert "open" not in fold.attributes
    summaries = [e.read_text() for e in fold.list_elements() if e.tag == "summary"]
    assert summaries == [FOLD]


@pytest.fixture
def styled_pages(factory):
    """The page with both marks in it, in light and in dark."""
    add_row(factory, False, True, False, True, False)
    source = load_source(factory)
    return [StyledPage(source, is_dark=is_dark) for is_dark in (False, True)]


def read_size(page, box, side):
    """Return the largest size that a box, or something in it, asks for."""
    sizes = [0]
    for element in box.link.list_elements():
        # A browser ignores the size of something that is only a part of a line.
        is_block = page.read(element, "display") not in (None, "inline")
        is_block |= element.tag not in INLINE_TAGS
        is_block |= page.read(page.parents[element], "display") in SIDE_BY_SIDE
        if is_block:
            asked = (page.read_length(element, n) for n in (f"min-{side}", side))
            sizes += [size or 0 for size in asked]
    return max(sizes)


def test_the_boxes_stand_in_a_row_and_are_large_enough(styled_pages):
    """A box is too small for a thumb, or stands below the one before."""
    page = styled_pages[0]
    boxes = list_boxes(page)
    assert len(boxes) == 5
    for box in boxes:
        for side in ("width", "height"):
            size = read_size(page, box, side)
            assert size >= SMALLEST_BOX, f"The {side} is {size} px"
        # Each box can stand in a list item of its own.
        around = [page.read(e, "display") for e in page.list_ancestors(box.link)[:2]]
        own = page.read(box.link, "display") or "inline"
        assert set(around) & set(SIDE_BY_SIDE) or own.startswith("inline-")


def read_mark_colors(page, words):
    """Return the text and background color of the mark that these words start with."""
    [[holder, *_]] = page.find_holders(words, within=find_card(page))
    return page.read_text_color(holder), page.read_background_color(holder)


def is_green(color):
    red, green, blue = color
    return green > red and green > blue


def is_yellow(color):
    red, green, blue = color
    return red >= green > blue and red - blue > 40


def test_the_marks_are_green_and_yellow(factory):
    """The mark before the result has the color of the other result, or none."""
    add_row(factory, False, True)
    good_day = load_source(factory)
    add_finished(factory, "Story C", has_trouble=True)
    bad_day = load_source(factory)

    for is_dark in (False, True):
        good_page = StyledPage(good_day, is_dark=is_dark)
        colors = read_mark_colors(good_page, "✓ Healthy")
        assert any(map(is_green, colors)), colors
        bad_page = StyledPage(bad_day, is_dark=is_dark)
        colors = read_mark_colors(bad_page, "! Needs a look")
        assert any(map(is_yellow, colors)), colors


def test_the_text_of_the_card_stands_out(styled_pages):
    """The green or yellow text is too faint in light or dark."""
    for page in styled_pages:
        inside = find_card(page).list_elements()
        for holder in page.list_text_holders():
            if holder in inside:
                text = page.read_text_color(holder)
                contrast = measure_contrast(text, page.read_background_color(holder))
                shown = holder.read_text()[:80]
                assert contrast >= 4.5, f"{contrast:.2f} to 1: {shown}"


def test_a_name_cannot_add_markup(factory):
    """The name of a story adds a picture or an attribute to the page."""
    name = """<img src=x> "a" onclick='b' & <b>c</b>"""
    add_finished(factory, name, has_trouble=True)

    page = load_page(factory)
    [box] = list_boxes(page)
    assert name in box.label
    assert read_description(page).startswith(f"{name} Broke at: Build.")
    inside = find_card(page).list_elements()
    assert not [e for e in inside if e.tag == "img" or "onclick" in e.attributes]
