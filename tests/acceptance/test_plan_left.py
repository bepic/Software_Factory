"""The top of the page says what needs the owner, and what is left of the plan.

The page is written for a made-up moment: render() gets the time, as it does from
write_status_page(). The reports and the times of the stories are put into the ledger as
if they had come in then. The days are those of the examples in the story. plan_card.py
says how the tests read the card.

No browser runs here, so the change at the refill while the page stays open is only
checked at the demo.
"""

import re
from datetime import datetime, timedelta

import psycopg
import pytest
from claude_limits import HOUR, find_reset, show_time
from finished_stories import AGENTS
from plan_card import (
    COPILOT,
    LASTS,
    REFILLED,
    TITLE,
    TOO_EARLY,
    find_card,
    find_fill,
    read_card,
)
from shown_page import ShownPage
from styled_page import StyledPage, measure_contrast
from test_factory_health import is_green, is_yellow
from test_open_step import claim
from test_story_explains_itself import TIME
from test_story_path import add_story, bring_into_state, finish_job, move_to
from test_what_we_are_building import propose

from factory import ledger
from factory.ledger import ClaudeLimit
from factory.status import read_status
from factory.status_page import render

HEADING = "What we are building and why"
FIRST_STEP = "architecture_check"
QUIET = "Nothing is running. Nothing waits for you."
NONE_QUEUED = "No story is queued, so nothing starts by itself."


def at(day, hour, minute=0):
    """Return a time in December 2026. Day 33 is January 2."""
    start = datetime(2026, 12, 1, hour, minute)
    return (start + timedelta(days=day - 1)).astimezone()


# Wednesday, December 30.
AFTER_THE_STORIES = at(30, 9, 30)
REPORTED = at(30, 10, 30)
NOW = at(30, 10, 45)
FIVE_HOUR_REFILL = at(30, 13, 40)
WEEK_REFILL = at(33, 18)


class Plan:
    """A factory whose reports and stories have made-up times."""

    def __init__(self, factory, admin_address, run_id):
        self.factory = factory
        self.admin_address = admin_address
        self.run_id = run_id

    def change(self, *commands):
        with psycopg.connect(self.admin_address) as admin:
            # History refuses changes, and only a test may pretend to be older.
            admin.execute("set session_replication_role = replica")
            for query, values in commands:
                admin.execute(query, values)

    def report(self, moment, five_hour=None, week=None, week_refill=WEEK_REFILL):
        """Store the shares that Claude reported as used at this moment."""
        self.report_windows(
            moment,
            (five_hour, FIVE_HOUR_REFILL if five_hour is not None else None),
            (week, week_refill if week is not None else None),
        )

    def report_windows(self, moment, five_hour, week=(None, None)):
        query = (
            "insert into factory.allowance (run_id, reported_at, five_hour_used, "
            "five_hour_resets_at, seven_day_used, seven_day_resets_at) "
            "values (%s, %s, %s, %s, %s, %s)"
        )
        self.change((query, [self.run_id, moment, *five_hour, *week]))

    def finish_story(self, name, began, ended):
        story_id = add_story(self.factory, name)
        move_to(self.factory, "architecture_record")
        finish_job(self.factory, "passed")
        jobs = "job_id in (select id from factory.job where story_id = %s)"
        events = "update factory.job_event set happened_at = %s where"
        self.change(
            (f"{events} {jobs}", [began, story_id]),
            (
                f"{events} id = (select max(id) from factory.job_event where {jobs})",
                [ended, story_id],
            ),
            (
                f"update factory.verdict set recorded_at = %s where {jobs}",
                [ended, story_id],
            ),
            (
                "update factory.job set created_at = %s, claimed_at = %s "
                "where story_id = %s",
                [began, began, story_id],
            ),
        )

    def finish_stories(self, first_share, *shares, refills=()):
        """Finish stories one after the other, each with its report just before.

        The first share is that of the first report, before any of the stories.
        """
        refills = refills or [WEEK_REFILL] * (len(shares) + 1)
        self.report(at(28, 8), week=first_share, week_refill=refills[0])
        for number, share in enumerate(shares, 1):
            hour = 8 + number
            self.finish_story(f"Story {number}", at(28, hour), at(28, hour, 50))
            self.report(at(28, hour, 45), week=share, week_refill=refills[number])
            # Claude can leave the week out of a report.
            self.report(at(28, hour, 48), five_hour=0.44)
        # This one says nothing new.
        self.report(AFTER_THE_STORIES, week=shares[-1], week_refill=refills[-1])

    def write(self, now=NOW):
        return render(read_status(self.factory.runner), now)

    def read_page(self, now=NOW):
        return ShownPage(self.write(now)).read_shown()

    def read_card(self, now=NOW):
        return read_card(ShownPage(self.write(now)))


@pytest.fixture
def plan(factory, test_ledger, planning_run_id):
    # The planning run already belongs to a workstream, so no test needs its own.
    return Plan(factory, test_ledger.admin_address, planning_run_id)


def add_in_state(factory, name, state):
    add_story(factory, name)
    bring_into_state(factory, FIRST_STEP, state)


def make_one_of_each(factory):
    for state in ("waiting on you", "blocked", "running", "queued"):
        add_in_state(factory, f"Story {state}", state)


def make_two_of_each(factory):
    """Use two kinds of things that wait, and both that are blocked."""
    add_in_state(factory, "Waiting", "waiting on you")
    propose(factory, "goal", "Meadow")
    add_in_state(factory, "Stuck", "blocked")
    stray = {"story_id": None, "detail": "Branch story-9 belongs to no story"}
    ledger.record_drift(factory.runner, [stray])
    for number in (1, 2):
        add_story(factory, f"Running {number}")
        ledger.claim_job(factory.runner, f"runner {number}")
    for number in (1, 2):
        add_story(factory, f"Queued {number}")


@pytest.mark.parametrize(
    ("prepare", "waiting", "sentence"),
    [
        (lambda _: None, 0, QUIET),
        (
            make_one_of_each,
            1,
            "1 story is running. 1 story is queued. 1 question waits for you. "
            "1 thing is blocked.",
        ),
        (
            make_two_of_each,
            2,
            "2 stories are running. 2 stories are queued. 2 questions wait for you. "
            "2 things are blocked.",
        ),
    ],
    ids=["nothing", "one", "two"],
)
def test_the_sentence_says_what_the_counts_said(plan, prepare, waiting, sentence):
    """A number is wrong, a part is missing, or "1 stories are" is shown."""
    prepare(plan.factory)

    source = plan.write()
    page = ShownPage(source).read_shown()
    start = rf"Factory status Written {TIME} {re.escape(sentence)} {HEADING}"
    assert re.match(start, page), page[:500]
    assert f"<title>({waiting}) Factory status</title>" in source


def find_top_links(page):
    """List the links that stand above the first section."""
    end = next(i for i, e in enumerate(page.elements) if e.tag == "h2")
    return [e for e in page.elements[:end] if e.tag == "a"]


def is_blue(color):
    # The page's grays differ by up to 27 here, and its two blues by over 100.
    return color[2] - color[0] > 60


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
def test_only_what_needs_the_owner_is_a_blue_link(plan, is_dark):
    """A tap leads to the wrong place or hides something, or another part is blue."""
    make_two_of_each(plan.factory)

    page = StyledPage(plan.write(), is_dark=is_dark)
    links = find_top_links(page)
    texts = [link.read_text().rstrip(".") for link in links]
    assert texts == ["2 questions wait for you", "2 things are blocked"]
    sections = ("Waiting on you What needs", "Blocked What is stuck")
    for link, section in zip(links, sections, strict=True):
        assert is_blue(page.read_text_color(link))
        target_id = link.attributes["href"].removeprefix("#")
        target = page.find(target_id)
        # The heading itself, or the section that starts with it.
        assert target.read_text().startswith(section.split(" What")[0])
        around = [target, *page.list_ancestors(target)]
        assert any(e.read_text().startswith(section) for e in around)
        assert page.read_shown(target_id) == page.read_shown()
    [others] = page.find_holders(r"2 stories are running\. 2 stories are queued\.")
    assert not any(is_blue(page.read_text_color(holder)) for holder in others)


def test_nothing_is_a_link_on_a_quiet_day(plan):
    """The words that nothing waits look like something to tap."""
    page = StyledPage(plan.write())

    [holders] = page.find_holders(re.escape(QUIET))
    assert not any(is_blue(page.read_text_color(holder)) for holder in holders)
    assert find_top_links(page) == []


def wait_for_claude(factory, reset):
    """Stop a new story at a Claude limit. It stays in the queue."""
    story_id = add_story(factory, "Limited")
    run_id = ledger.start_run(
        factory.runner,
        agent_id=ledger.find_entity(factory.runner, "agent", AGENTS[FIRST_STEP]),
        subject_id=story_id,
        stage=FIRST_STEP,
        tool="stand-in",
        model="none",
        billing="subscription",
        job_id=claim(factory),
    )
    limit = ClaudeLimit("five_hour", reset)
    ledger.wait_for_limit(factory.runner, run_id, "Limit reached", limit)
    return story_id


def test_the_top_of_the_page_is_in_order_during_a_wait(plan):
    """The wait stands below a card, or the plan above "Factory health"."""
    plan.finish_story("Kettle", at(28, 9), at(28, 10))
    reset = find_reset(3 * HOUR)
    wait_for_claude(plan.factory, reset)
    # The ledger compares a wait with the real time.
    now = datetime.now().astimezone()
    plan.report_windows(now, (1, datetime.fromtimestamp(reset).astimezone()))

    page = plan.read_page(now + timedelta(minutes=1))
    start = (
        "Nothing is running. 1 story is queued. Nothing waits for you. "
        f"Waiting for your 5 hour Claude limit It resets {show_time(reset)}. "
        "Then the work goes on by itself. Factory health ✓ Healthy "
    )
    assert start in page, page[:700]
    rest = page.split(start)[1]
    order = rf"[^%]*Record what changed no trouble {TITLE} Next few hours Used up "
    assert re.match(rf"{order}.*? {re.escape(COPILOT)} {HEADING}", rest), rest[:900]


@pytest.mark.parametrize("has_reset", [True, False], ids=["reset", "no reset"])
def test_a_wait_without_a_queued_story_promises_nothing(plan, has_reset):
    """The page says that work goes on, but no story is there to go on with."""
    reset = find_reset(3 * HOUR) if has_reset else None
    story_id = wait_for_claude(plan.factory, reset)
    # A queued story that doesn't match git is held back, so it is blocked.
    mismatch = {"story_id": story_id, "detail": "The branch has moved"}
    ledger.record_drift(plan.factory.runner, [mismatch])

    line = f"It resets {show_time(reset)}." if reset else "Claude gave no reset time."
    page = plan.read_page(datetime.now().astimezone())
    assert (
        f"{QUIET} 1 thing is blocked. Waiting for your 5 hour Claude limit "
        f"{line} {NONE_QUEUED} {HEADING}"
    ) in page, page[:500]


def test_a_good_day_reads_as_in_the_example(plan):
    """A line, a word or the order of the approved example is different."""
    plan.finish_stories(0.03, 0.04, 0.05, 0.06, 0.07, 0.08)
    plan.report(REPORTED, five_hour=0.08, week=0.08)

    page = plan.read_page()
    assert f"{QUIET} Factory health ✓ Healthy" in page, page[:500]
    assert (
        f" {TITLE} Next few hours 92% left Refills today at 1:40 PM. {LASTS} "
        f"This week 92% left Refills Saturday at 6 PM. {LASTS} "
        "Enough for more than 20 more stories. "
        f"Reported Wed Dec 30 at 10:30 AM. {COPILOT} {HEADING}"
    ) in page, page[:1500]


def test_a_bad_day_reads_as_in_the_example(plan):
    """The time it runs out is wrong, or both numbers of blocked things differ."""
    plan.finish_stories(0.54, 0.57, 0.60, 0.64, 0.67, 0.70)
    plan.report(at(30, 11, 40), five_hour=0.85, week=0.70)
    for name, state in (
        ("Kettle", "waiting on you"),
        ("Violin", "waiting on you"),
        ("Saddle", "blocked"),
        ("Ribbon", "running"),
    ):
        add_in_state(plan.factory, name, state)

    # The time of the report counts for the pace, not that of the page.
    page = plan.read_page(at(30, 12, 5))
    top = "1 story is running. 2 questions wait for you. 1 thing is blocked. "
    assert f"{top}Factory health ! Needs a look" in page, page[:500]
    assert "ran without trouble. 1 thing is blocked now." in page
    assert (
        f" {TITLE} Next few hours 15% left Refills today at 1:40 PM. "
        "At your pace so far, it runs out today at about 12:10 PM. "
        "This week 30% left Refills Saturday at 6 PM. "
        "At your pace so far, it runs out Friday at about 2:10 AM. "
        "Enough for about 9 more stories. "
        f"Reported Wed Dec 30 at 11:40 AM. {COPILOT} {HEADING}"
    ) in page, page[:1500]


@pytest.mark.parametrize("used", [0.996, 1.04])
def test_a_used_up_plan_says_only_when_it_refills(plan, used):
    """The page says "-4% left", or gives a pace when nothing is left."""
    plan.finish_stories(0.10, 0.40, 0.70, used)

    assert plan.read_card() == (
        f"{TITLE} This week Used up Refills Saturday at 6 PM. "
        f"Reported Wed Dec 30 at 9:30 AM. {COPILOT}"
    )


def test_a_passed_refill_hides_every_line_of_its_bar(plan):
    """The old number, pace or number of stories is shown for the new week."""
    plan.finish_stories(0.10, 0.20, 0.30, 0.40)

    assert plan.read_card(at(33, 18, 1)) == (
        f"{TITLE} This week {REFILLED} Reported Wed Dec 30 at 9:30 AM. {COPILOT}"
    )


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize(
    ("used", "left", "has_color"),
    [(0.80, 20, is_green), (0.81, 19, is_yellow)],
    ids=["20 left", "19 left"],
)
def test_a_bar_is_yellow_below_20_percent(plan, used, left, has_color, is_dark):
    """The bar shows what is used, is yellow too early, or its words are faint."""
    plan.report(REPORTED, five_hour=used)

    page = StyledPage(plan.write(), is_dark=is_dark)
    assert f"Next few hours {left}% left " in read_card(page)
    color = page.read_background_color(find_fill(page, left))
    assert has_color(color), color
    inside = find_card(page).list_elements()
    for holder in page.list_text_holders():
        if holder in inside:
            shown = holder.read_text()[:80]
            colors = page.read_text_color(holder), page.read_background_color(holder)
            assert measure_contrast(*colors) >= 4.5, f"Too faint: {shown}"
            assert page.read_font_size(holder) >= 14, f"Too small: {shown}"


@pytest.mark.parametrize(
    ("refill", "words"),
    [
        (at(30, 23), "today at 11 PM"),
        (at(31, 0), "Thursday at 12 AM"),
        (at(31, 12), "Thursday at 12 PM"),
        (at(35, 9, 5), "Monday at 9:05 AM"),
        (at(36, 9), "Tuesday at 9 AM"),
        # A week ahead, "Wednesday" could also mean today.
        (at(37, 9, 30), "Jan 6 at 9:30 AM"),
    ],
    ids=["today", "midnight", "noon", "minutes", "6 days", "7 days"],
)
def test_the_refill_time_reads_well(plan, refill, words):
    """The day is ambiguous, noon and midnight are swapped, or a time says 6:00."""
    plan.report(REPORTED, week=0.08, week_refill=refill)

    assert f"This week 92% left Refills {words}. " in plan.read_card()


def test_today_is_the_day_the_page_was_written(plan):
    """The refill is "today" on the day of the report, not on that of the page."""
    plan.report(REPORTED, week=0.08, week_refill=at(31, 11))

    card = plan.read_card(at(31, 9))
    assert "Refills today at 11 AM. " in card, card
    assert "Reported Wed Dec 30 at 10:30 AM. " in card


@pytest.mark.parametrize(
    ("kind", "reported", "used", "line"),
    [
        ("five_hour", at(30, 9, 9), 0.5, TOO_EARLY),
        (
            "five_hour",
            at(30, 9, 11),
            0.5,
            "At your pace so far, it runs out today at about 9:40 AM.",
        ),
        ("week", at(27, 10), 0.4, TOO_EARLY),
        (
            "week",
            at(27, 11),
            0.4,
            "At your pace so far, it runs out Monday at about 12:30 PM.",
        ),
        ("five_hour", REPORTED, 0, LASTS),
    ],
    ids=["29 minutes", "31 minutes", "16 hours", "17 hours", "nothing used"],
)
def test_the_pace_needs_a_tenth_of_the_period(plan, kind, reported, used, line):
    """A few minutes already tell a pace, or no use at all stops the page."""
    plan.report(reported, **{kind: used})

    # By the time of the page, a tenth has passed in every case.
    card = plan.read_card(reported + timedelta(minutes=55))
    found = re.search(r"Refills [^.]+\. (.*) Reported ", card)
    assert found, card
    assert found[1] == line


def read_estimate(plan):
    """Return the line about the number of stories, or "" if there is none."""
    card = plan.read_card()
    pace = r"(?:until then|at about [\d:]+ [AP]M)\."
    found = re.search(rf"This week .*?{pace}(.*) Reported ", card)
    assert found, card
    return found[1].strip()


def test_the_number_of_stories_counts_from_the_story_before_them(plan):
    """Planning is left out, or work before or after these stories is counted."""
    # This story began before the first report, so it is not one of them.
    plan.finish_story("Before", at(28, 7), at(28, 10))
    plan.report(at(28, 8), week=0.10)
    plan.report(at(28, 9, 55), week=0.20)
    # Planning or a chat of the owner, between two stories.
    plan.report(at(28, 10, 20), week=0.28)
    for hour, share in ((11, 0.32), (12, 0.38), (13, 0.44)):
        plan.finish_story(f"Story {hour}", at(28, hour), at(28, hour, 50))
        plan.report(at(28, hour, 45), week=share)
    plan.report(REPORTED, week=0.50)

    # 24 points for 3 stories, and 50 are left.
    assert read_estimate(plan) == "Enough for about 6 more stories."


def test_without_an_older_report_the_first_one_counts(plan):
    """What was used before the first report is counted as used by the stories."""
    plan.finish_story("Before", at(28, 6), at(28, 7))
    plan.finish_stories(0.10, 0.20, 0.30, 0.40)

    # 30 points for 3 stories, and 60 are left.
    assert read_estimate(plan) == "Enough for about 6 more stories."


def test_only_the_newest_five_stories_count(plan):
    """An old, expensive story still makes the number too low."""
    plan.finish_stories(0.02, 0.22, 0.26, 0.30, 0.34, 0.38, 0.42)

    # 20 points for 5 stories, and 58 are left.
    assert read_estimate(plan) == "Enough for about 14 more stories."


@pytest.mark.parametrize(
    ("shares", "refills"),
    [
        ((0.70, 0.80, 0.12, 0.30), ()),
        ((0.04, 0.10, 0.20, 0.30), [at(28, 10)] * 2 + [at(35, 10)] * 2),
    ],
    ids=["the share drops", "the share is higher"],
)
def test_a_new_week_is_counted_from_zero(plan, shares, refills):
    """The new week is subtracted from the old one, or its first part is lost."""
    plan.finish_stories(*shares, refills=refills)

    # 40 or 36 points for 3 stories, and 70 are left.
    assert read_estimate(plan) == "Enough for about 5 more stories."


@pytest.mark.parametrize(
    ("shares", "line"),
    [
        ((0.31, 0.34, 0.37, 0.40), "Enough for about 20 more stories."),
        ((0.10, 0.30, 0.50, 0.70), "Enough for about 1 more story."),
        ((0.10, 0.35, 0.60, 0.85), "Enough for less than one more story."),
        # Computers can get a little less than 3 for 58 minus 55.
        ((0.55, 0.56, 0.57, 0.58), "Enough for more than 20 more stories."),
        (
            (0.10, 0.10, 0.11, 0.12),
            "Your last 3 stories used too little of it to estimate.",
        ),
        (
            (0.10, 0.10, 0.11, 0.11, 0.12),
            "Your last 4 stories used too little of it to estimate.",
        ),
        ((0.10, 0.30, 0.50), ""),
    ],
    ids=["twenty", "one", "none", "just enough", "too little", "4 stories", "2"],
)
def test_the_number_of_stories_is_rounded_down(plan, shares, line):
    """The page promises a story too many, or guesses from too little."""
    plan.finish_stories(*shares)

    assert read_estimate(plan) == line
