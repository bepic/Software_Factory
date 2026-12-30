"""The factory keeps each report of how full the allowance is, and shows the newest.

The factory runs with its real translator for Claude Code. Only Claude Code itself is
played, as claude_limits.py explains. Every report here is REAL_MESSAGE from that file,
which the story gives too, with other values where a test needs them.

The table is `allowance`. Its columns can have any names, and a report can be one row
or one row for each allowance. The tests look for these values in it: the share as a
number with decimals, such as 0.01, both times as timestamps, and the id of the run.

On the page, each line is in an element of its own that starts a new line: a <div>, a
<p>, or something with `display: block`, `flex` or `grid`.
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from claude_limits import (
    ANSWER,
    DAY,
    HOUR,
    NO_ANSWER,
    REAL_MESSAGE,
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
from interruptions import run_to_the_end
from project import WRITE_CODE, WRITE_TEST, run_command
from shown_page import ShownPage
from styled_page import StyledPage
from test_interrupted_step import MERGED
from test_open_step import INLINE_TAGS
from test_step_line import load_source
from test_story_opens_from_the_map import find_entry_id

from factory import ledger
from factory.planning import hold_conversation

HEADING = "What we are building and why"
ALL_DONE = "0 waiting on you 0 blocked 0 running 0 queued"
ONE_QUEUED = "0 waiting on you 0 blocked 0 running 1 queued"
NAMES = {"five_hour": "5 hours", "seven_day": "Week"}
TOO_COSTLY = NO_ANSWER | {"modelUsage": ANSWER["modelUsage"], "total_cost_usd": 1.5}
GOOD = {"utilization": 0.9, "resetsAt": REAL_MESSAGE["resetsAt"], "status": "allowed"}
# What the story calls missing or odd. Nobody has seen Claude send one of these.
ODD_WINDOWS = [
    None,
    "full",
    [],
    {},
    {"utilization": 0.9},
    {"resetsAt": GOOD["resetsAt"]},
    *(GOOD | {"utilization": odd} for odd in (None, "a lot", True, -0.9, [0.9])),
    *(GOOD | {"resetsAt": odd} for odd in (None, "soon", True, 1e30, {})),
]


def fill(share, seconds_ahead=3 * HOUR):
    """Return an allowance of which this share is used."""
    return GOOD | {"utilization": share, "resetsAt": find_reset(seconds_ahead)}


def report(**windows):
    return tell_limit(unifiedWindows=windows)


def run_with_reports(story, logins, monkeypatch, *reports):
    """Run a story to its end, in which only the first agent makes these reports."""
    use_claude(story, monkeypatch, "architect")
    story.write_script(
        architecture_check=[{"say": [TOKENS, *reports, ANSWER]}],
        architecture_record=[{"say": [ANSWER]}],
    )
    run_to_the_end(story, logins)


def list_kept(test_ledger):
    """Return the values of each row about the allowance."""
    with psycopg.connect(test_ledger.admin_address) as admin:
        [(is_there,)] = admin.execute(
            "select to_regclass('factory.allowance') is not null"
        ).fetchall()
        assert is_there, "The ledger has no table allowance"
        return admin.execute("select * from factory.allowance").fetchall()


def list_shares(rows):
    # Ids are whole numbers of another type.
    values = [value for row in rows for value in row]
    return sorted(float(v) for v in values if isinstance(v, float | Decimal))


def list_moments(row):
    return {value for value in row if isinstance(value, datetime)}


def describe(kind, window):
    share = round(window["utilization"] * 100)
    return f"{NAMES[kind]}: {share}% used, resets {show_time(window['resetsAt'])}"


def assert_shown(source, before, lines, started):
    """Check that only these lines stand between this text and the first section."""
    passed = datetime.now(UTC) - started
    minutes = range(int(passed.total_seconds() // 60) + 2)
    expected = [
        " ".join([before, f"Claude allowance, reported {moment}", *lines, HEADING])
        for moment in (show_time(started + timedelta(minutes=n)) for n in minutes)
    ]
    page = ShownPage(source).read_shown()
    assert any(text in page for text in expected), (
        f"No {expected[0]!r} in: {page[:700]}"
    )


def test_every_report_is_kept_with_its_run_and_time(
    story, logins, monkeypatch, test_ledger
):
    """A later report replaces the real message, or its reset or run is lost."""
    use_claude(story, monkeypatch, "lead")
    later = report(five_hour=fill(0.02), seven_day=fill(0.08, 4 * DAY))
    # The third one says the same as the second, but it is a report of its own.
    say = [TOKENS, tell_limit(), later, later, ANSWER]
    story.write_script(building=[WRITE_CODE | {"say": say}])
    started = datetime.now(UTC)

    run_to_the_end(story, logins)

    ended = datetime.now(UTC)
    rows = list_kept(test_ledger)
    assert list_shares(rows) == pytest.approx([0.01, 0.02, 0.02, 0.07, 0.08, 0.08])
    [run] = [run for run in story.list_runs() if run["stage"] == "building"]
    assert all(run["id"] in row for row in rows)
    windows = later["rate_limit_info"]["unifiedWindows"].values()
    seconds = [1798615200, 1798930800, *(window["resetsAt"] for window in windows)]
    resets = {datetime.fromtimestamp(moment, UTC) for moment in seconds}
    assert resets <= set().union(*map(list_moments, rows))
    reported = [list_moments(row) - resets for row in rows]
    assert all(reported), "A row has no time of the report"
    assert all(started <= moment <= ended for row in reported for moment in row)
    assert len(set().union(*reported)) >= 3


@pytest.mark.parametrize(
    "ending",
    [
        {"say": [TOKENS, tell_limit(), NO_ANSWER], "exit": 1},
        {"say": [TOKENS, tell_limit()], "exit": 1},
        {"say": [TOKENS, tell_limit(), TOO_COSTLY], "exit": 1},
        stop_at_limit(
            resetsAt=find_reset(3 * HOUR),
            unifiedWindows=REAL_MESSAGE["unifiedWindows"],
        ),
    ],
    ids=["no answer", "crash", "cost cap", "limit"],
)
def test_reports_of_unsuccessful_runs_are_kept(
    story, logins, monkeypatch, test_ledger, ending
):
    """A report is only stored once its run has succeeded."""
    use_claude(story, monkeypatch, "lead")
    story.write_script(building=[ending])

    run_to_the_end(story, logins)

    run = next(run for run in story.list_runs() if run["stage"] == "building")
    assert run["outcome"] != "succeeded"
    rows = list_kept(test_ledger)
    assert list_shares(rows) == pytest.approx([0.01, 0.07])
    assert all(run["id"] in row for row in rows)


def test_the_planners_reports_are_kept(story, agent, monkeypatch, test_ledger):
    """Planning uses the allowance unseen, or the planner is told how full it is."""
    ledger.register_entity(story.owner, "workstream", "Factory")
    use_claude(story, monkeypatch, "planner")
    command = [*story.config.agents["planner"].command, "--plan"]
    story.change_agent("planner", command=command)
    reply = ANSWER | {"structured_output": {"say": "Go on", "proposals": []}}
    reports = [report(five_hour=fill(share)) for share in (0.4321, 0.5432)]
    story.write_script(planning=[{"say": [told, reply]} for told in reports])
    messages = iter(["Hello", "And now?"])
    shown = []

    hold_conversation(
        story.runner,
        agent,
        story.config,
        "Factory",
        lambda: next(messages, None),
        shown.append,
    )

    assert shown == ["Go on", "Go on"]
    assert list_shares(list_kept(test_ledger)) == pytest.approx([0.4321, 0.5432])
    assert "0.4321" not in json.dumps(story.list_tasks("planning")[1]["task"])


def test_the_reports_of_the_writer_of_hidden_tests_are_kept(
    story, logins, monkeypatch, test_ledger
):
    """Writing hidden tests uses the allowance unseen."""
    draft = ledger.Draft("epic", "Sums", {"text": "Do sums"}, "Needed")
    proposal_id = ledger.propose_as_person(story.owner, story.person_id, draft)
    ledger.approve_proposal(story.owner, proposal_id, story.person_id)
    epic_id = ledger.find_entity(story.owner, "epic", "Sums")
    ledger.add_example_outcome(story.owner, epic_id, story.person_id, "2 and 2 is 4")
    use_claude(story, monkeypatch, "examiner")
    # The stand-in finds no stage in this task, so it uses this list.
    story.write_script(planning=[{"say": [TOKENS, tell_limit(), ANSWER]}])

    result = run_command(story, logins, "check-examples", "Sums")

    assert result.returncode == 0, result.stderr
    assert list_shares(list_kept(test_ledger)) == pytest.approx([0.01, 0.07])


@pytest.mark.parametrize(
    ("odd_kind", "good_kind"),
    [("five_hour", "seven_day"), ("seven_day", "five_hour")],
)
def test_an_odd_allowance_is_left_out_of_its_report(
    story, logins, monkeypatch, test_ledger, odd_kind, good_kind
):
    """An odd value is stored, fails the run, or takes the good allowance with it."""
    shares = [0.11 + number / 100 for number in range(len(ODD_WINDOWS))]
    reports = [
        report(**{odd_kind: odd, good_kind: fill(share)})
        for odd, share in zip(ODD_WINDOWS, shares, strict=True)
    ]

    run_with_reports(story, logins, monkeypatch, *reports)

    assert list_shares(list_kept(test_ledger)) == pytest.approx(shares)
    assert story.list_stages()[-1] == MERGED
    assert len(story.list_tasks("architecture_check")) == 1


def test_a_report_without_any_allowance_is_not_kept(
    story, logins, monkeypatch, test_ledger
):
    """An empty report is stored, fails the run, or changes the page."""
    without = [report(five_hour=odd, seven_day=odd) for odd in ODD_WINDOWS]
    without += [tell_limit(unifiedWindows=odd) for odd in (None, "full", [], {})]
    empty = {"rate_limit_info": REAL_MESSAGE | {"unifiedWindows": None}}

    run_with_reports(story, logins, monkeypatch, *without, without[0] | empty)

    assert list_kept(test_ledger) == []
    assert story.list_stages()[-1] == MERGED
    assert len(story.list_tasks("architecture_check")) == 1
    page = ShownPage(load_source(story)).read_shown()
    assert f"{ALL_DONE} {HEADING}" in page
    assert "Claude allowance" not in page


@pytest.mark.parametrize("shares", [(0.01, 0.07), (0.126, 0.584), (0.996, 0.29)])
def test_the_page_shows_the_newest_report(story, logins, monkeypatch, shares):
    """The page shows an older report, swaps the two, or cuts off a percentage."""
    five_hour, seven_day = fill(shares[0]), fill(shares[1], 4 * DAY)
    older = report(five_hour=fill(0.44, HOUR), seven_day=fill(0.55, DAY))
    newest = report(seven_day=seven_day, five_hour=five_hour)
    started = datetime.now(UTC)

    run_with_reports(story, logins, monkeypatch, older, newest)

    lines = [describe("five_hour", five_hour), describe("seven_day", seven_day)]
    # First the page that the factory left, then one written while it is off.
    for source in (story.config.status_page.read_text(), load_source(story)):
        assert_shown(source, ALL_DONE, lines, started)


@pytest.mark.parametrize("kind", NAMES)
def test_an_allowance_missing_in_the_newest_report_has_no_line(
    story, logins, monkeypatch, kind
):
    """The missing allowance is filled in from an older report, or shown empty."""
    older = report(five_hour=fill(0.44), seven_day=fill(0.55, 4 * DAY))
    window = fill(0.66)
    started = datetime.now(UTC)

    run_with_reports(story, logins, monkeypatch, older, report(**{kind: window}))

    assert_shown(load_source(story), ALL_DONE, [describe(kind, window)], started)


@pytest.mark.parametrize("passed_kind", NAMES)
def test_a_passed_reset_hides_the_old_percentage(
    story, logins, monkeypatch, passed_kind
):
    """After a reset, the page still says how full the allowance was before."""
    windows = {kind: fill(0.44) for kind in NAMES}
    windows[passed_kind] = fill(0.55, -HOUR)
    lines = {kind: describe(kind, window) for kind, window in windows.items()}
    reset = show_time(windows[passed_kind]["resetsAt"])
    lines[passed_kind] = f"{NAMES[passed_kind]}: reset {reset}, no newer report yet"
    started = datetime.now(UTC)

    run_with_reports(story, logins, monkeypatch, report(**windows))

    assert_shown(load_source(story), ALL_DONE, lines.values(), started)


@pytest.mark.parametrize("has_reset", [True, False], ids=["reset", "no reset"])
def test_during_a_wait_the_lines_stand_below_it(story, logins, monkeypatch, has_reset):
    """The lines hide the wait, stand above it, or change until when it lasts."""
    use_claude(story, monkeypatch, "architect")
    windows = {"five_hour": fill(1, HOUR), "seven_day": fill(0.58, 4 * DAY)}
    reset = find_reset(3 * HOUR) if has_reset else None
    limited = stop_at_limit(resetsAt=reset, unifiedWindows=windows)
    story.write_script(architecture_check=[limited])
    started = datetime.now(UTC)

    run_to_the_end(story, logins)

    if has_reset:
        waits = [f"It resets {show_time(reset)}. Then the work goes on by itself."]
    else:
        waits = [
            f"Claude gave no reset time. The next try is after {moment}."
            for moment in list_times_in_half_an_hour(started)
        ]
    source = story.config.status_page.read_text()
    page = ShownPage(source).read_shown()
    [wait] = [line for line in waits if line in page]
    before = f"{ONE_QUEUED} Waiting for your 5 hour Claude limit {wait}"
    lines = [describe(kind, window) for kind, window in windows.items()]
    assert_shown(source, before, lines, started)


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
def test_the_lines_are_small_and_grey(story, logins, monkeypatch, is_dark):
    """The lines look like something that needs the owner, or run into one another."""
    passed, week = fill(0.44, -HOUR), fill(0.07, 4 * DAY)
    told = report(five_hour=passed, seven_day=week)

    run_with_reports(story, logins, monkeypatch, told)

    page = StyledPage(load_source(story), is_dark=is_dark)
    [body] = [element for element in page.elements if element.tag == "body"]
    [holders] = page.find_holders(r"Claude allowance, .* Week: 7% used, [^:]*:\d+")
    for holder in holders:
        assert page.read_font_size(holder) < page.read_font_size(body)
        color = page.read_text_color(holder)
        assert color != page.read_text_color(body)
        # The page's grays differ by up to 27 here, and its two blues by over 100.
        assert color[2] - color[0] < 60
    lines = [
        element.read_text()
        for element in page.shown
        if element.tag not in INLINE_TAGS
        or page.read(element, "display") in ("block", "flex", "grid")
    ]
    reset = show_time(passed["resetsAt"])
    assert f"5 hours: reset {reset}, no newer report yet" in lines
    assert describe("seven_day", week) in lines


def test_the_lines_are_hidden_while_a_story_is_opened(story, logins, monkeypatch):
    """The lines stand above a story that the owner reads."""
    run_with_reports(story, logins, monkeypatch, report(five_hour=fill(0.44)))

    page = ShownPage(load_source(story))
    assert "Claude allowance, reported" in page.read_shown()
    opened = page.read_shown(find_entry_id(page, "Add numbers"))
    assert "Claude allowance" not in opened
    assert "44% used" not in opened


def test_a_full_allowance_stops_nothing(story, logins, monkeypatch, test_ledger):
    """The factory waits, or skips a second try, because a report says 100%."""
    use_claude(story, monkeypatch, "architect")
    full = {kind: fill(1) | {"status": "rejected"} for kind in NAMES}
    told = [TOKENS, report(**full)]
    story.write_script(
        architecture_check=[
            {"say": [*told, NO_ANSWER], "exit": 1},
            {"say": [*told, ANSWER]},
        ],
        architecture_record=[{"say": [*told, ANSWER]}],
    )

    run_to_the_end(story, logins)

    assert list_shares(list_kept(test_ledger)) == [1] * 6
    assert list_waits(test_ledger) == []
    assert len(story.list_tasks("architecture_check")) == 2
    assert story.list_stages()[-1] == MERGED
    assert ask_for_work(story, logins) == "No work.\n"


def test_no_agent_is_told_about_the_allowance(story, logins, monkeypatch, test_ledger):
    """An agent hurries or stops early because its task says how full it is."""
    use_claude(story, monkeypatch, "architect", "test_writer", "lead", "reviewer")
    window = fill(0.4321)
    done = {"say": [TOKENS, report(five_hour=window), ANSWER]}
    story.write_script(
        architecture_check=[done],
        test_writing=[WRITE_TEST | done],
        building=[WRITE_CODE | done],
        reviewing=[done],
        architecture_record=[done],
    )

    run_to_the_end(story, logins)

    assert list_shares(list_kept(test_ledger)) == pytest.approx([0.4321] * 5)
    entries = (story.folder / "tasks.jsonl").read_text().splitlines()
    tasks = [json.dumps(json.loads(entry)["task"]) for entry in entries]
    assert len(tasks) == 5
    for told in ("0.4321", "43%", str(window["resetsAt"]), "allowance"):
        assert not any(told in task for task in tasks), f"A task contains {told}"
