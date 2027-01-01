"""A finished row asks for one final yes, which names the version to update to."""

import re
import signal
from datetime import datetime, timedelta

import pytest
from claude_limits import (
    ANSWER,
    HOUR,
    ask_for_work,
    find_reset,
    show_time,
    stop_at_limit,
    use_claude,
)
from final_yes import (
    ASK,
    ONE_QUESTION,
    PASS,
    QUIET,
    WARNINGS,
    approve,
    describe_answers,
    describe_unfinished,
    end_question,
    find_item,
    find_main,
    find_only_card,
    find_question,
    list_cards,
    list_stories_on,
    pass_demo,
    read_card,
    read_card_of,
    refuse,
    say_yes_to,
    write_story_script,
)
from interruptions import STILL_BUSY, run_to_the_end, stop_during
from project import run_command
from shown_page import ShownPage
from story_rows import approve_row, describe, propose, read_home, start_row
from test_open_step import let_time_pass  # noqa: F401
from test_row_on_the_page import NAMES, start_agent
from test_step_line import load_source
from test_story_explains_itself import NEW_BODY, converse, reply  # noqa: F401
from test_story_explains_itself import describe as describe_proposal
from test_story_opens_from_the_map import find_entry_id, find_part, list_links, read_id
from test_story_path import add_story

from factory import ledger
from factory.ledger import ClaudeLimit
from factory.status import read_status
from factory.status_page import render
from factory.workspace import run_git

DAY = 24 * HOUR


def finish_row(factory, logins, *names, **script):
    """Merge every story of a new row, without anything to see on the way."""
    write_story_script(factory, **script)
    start_row(factory, logins, *names, demoable=False)
    run_to_the_end(factory, logins)


def read_title(page):
    [title] = [e.read_text() for e in page.elements if e.tag == "title"]
    return title


def list_final_cards(factory):
    return list_cards(ShownPage(load_source(factory)))


def test_the_card_appears_when_you_end_the_last_story(
    factory,
    logins,
    let_time_pass,  # noqa: F811
):
    """The card comes too early, needs a new start, or misses a part."""
    write_story_script(factory, architecture_check=[PASS, PASS, ASK])
    signs = ["You see first what needs you", "The <b>rest</b> comes below"]
    # The second story is without such a list, and the last one ends.
    bodies = [
        NEW_BODY | {"worked_when": signs},
        describe(),
        NEW_BODY | {"worked_when": ["You see what comes next"]},
    ]
    items = [
        propose(factory, name, body=body)
        for name, body in zip(NAMES, bodies, strict=True)
    ]
    approve_row(factory, logins, *items)
    run_to_the_end(factory, logins)
    find_question(factory, NAMES[2], "architecture_check")
    assert list_final_cards(factory) == [], "A card before the last story ended"
    let_time_pass(3 * DAY)

    started = datetime.now().astimezone()
    end_question(factory, logins, NAMES[2])
    ended = datetime.now().astimezone()

    # The command itself has written the page, because the factory isn't running.
    page = ShownPage(factory.config.status_page.read_text())
    card = read_card_of(page)
    assert card in [
        f"Try these stories together · since {show_time(moment)} 1. {NAMES[0]} "
        f"{signs[0]} {signs[1]} 2. {NAMES[1]} "
        f"3. {NAMES[2]}: ended, not in this version {WARNINGS} "
        f"Version to try: {find_main(factory)} {describe_answers(find_item(factory))}"
        for moment in (started, ended)
    ]
    assert find_part(page, find_only_card(page)) == "Waiting on you"


def test_each_merged_story_on_the_card_is_a_link(factory, logins):
    """A name on the card opens nothing, or opens another story."""
    finish_row(factory, logins, *NAMES)

    page = ShownPage(load_source(factory))
    links = [
        (link.read_text(), read_id(link)) for link in list_links(find_only_card(page))
    ]
    assert links == [(name, find_entry_id(page, name)) for name in NAMES]


def test_the_time_on_the_card_stays(factory, logins):
    """The card shows when the page was written, not when the card appeared."""
    finish_row(factory, logins, "First", "Second")
    today = read_card(factory)

    later = datetime.now().astimezone() + timedelta(days=1)
    page = ShownPage(render(read_status(factory.runner), later))
    assert read_card_of(page) == today


def test_the_version_is_main_right_after_the_merge(factory, logins):
    """After a stop, the card names whatever main is by then, or only the branch."""
    merge = factory.config.commands.merge
    write_story_script(factory)
    start_row(factory, logins, "First", "Second", demoable=False)
    # Merges as before, and then kills the factory that started it.
    kill = '"$@" && kill -9 $PPID'
    factory.change_command("merge", ["sh", "-c", kill, "sh", *merge])
    for _ in ("First", "Second"):
        assert run_command(factory, logins, "run").returncode == -signal.SIGKILL
    version = find_main(factory)
    factory.change_command("merge", merge)
    # Someone else's change, which the factory did not merge.
    message = ("--allow-empty", "--message", "A repair by hand")
    run_git(factory.repository, "commit", "--quiet", *message)
    run_to_the_end(factory, logins)

    assert f"Version to try: {version} " in read_card(factory)


def test_the_version_contains_a_story_from_outside_the_row(factory, logins):
    """The card names the row's own last merge, although the factory merged later."""
    write_story_script(factory, architecture_check=[PASS, ASK])
    start_row(factory, logins, "First", "Second", demoable=False)
    run_to_the_end(factory, logins)
    before = find_main(factory)
    outside = propose(factory, "Outside", body=describe(demoable=False))
    approve(factory, logins, outside)
    run_to_the_end(factory, logins)
    assert find_main(factory) != before
    end_question(factory, logins, "Second")

    card = read_card(factory)
    assert f"Version to try: {find_main(factory)} " in card
    assert list_stories_on(card) == (
        "1. First 2. Second: ended, not in this version Also in this version: Outside"
    )


def test_the_card_names_what_else_was_merged_since_the_row_was_approved(
    factory, logins
):
    """A story is missing because you approved it before the row, or one is too much."""
    write_story_script(factory, architecture_check=[PASS, ASK])
    body = describe(demoable=False)
    approve(factory, logins, propose(factory, "Before", body=body))
    run_to_the_end(factory, logins)
    # Approved before the row, and built after that.
    for name in ("Ended", "Waited", "Later"):
        approve(factory, logins, propose(factory, name, body=body))
    start_row(factory, logins, "First", "Second", demoable=False)
    run_to_the_end(factory, logins)
    end_question(factory, logins, "Ended")

    stories = list_stories_on(read_card(factory))
    start = "1. First 2. Second Also in this version: "
    assert stories.startswith(start), stories
    others = stories.removeprefix(start)
    found = re.findall("Before|Ended|Waited|Later|First|Second", others)
    assert sorted(found) == ["Later", "Waited"]


def test_a_row_without_a_merge_closes_without_a_card(factory, logins):
    """A row in which nothing was merged asks for a yes, or stays open forever."""
    write_story_script(factory, architecture_check=[ASK, ASK])
    start_row(factory, logins, "First", "Second", demoable=False)
    for name in ("First", "Second"):
        run_to_the_end(factory, logins)
        end_question(factory, logins, name)
    assert list_final_cards(factory) == []
    assert QUIET in read_home(factory)

    start_row(factory, logins, "Third", "Fourth", demoable=False)
    run_to_the_end(factory, logins)
    assert list_stories_on(read_card(factory)) == "1. Third 2. Fourth"


def test_the_card_counts_only_while_you_can_answer_it(factory, logins):
    """You are asked for a yes that is refused, or are not told why it is refused."""
    finish_row(factory, logins, "First", "Second", architecture_check=[PASS, PASS, ASK])
    item = find_item(factory)
    page = ShownPage(load_source(factory))
    assert ONE_QUESTION in page.read_shown()
    assert read_title(page).startswith("(1)")

    add_story(factory, "Outside")
    page = ShownPage(load_source(factory))
    assert "1 story is queued. Nothing waits for you." in page.read_shown()
    assert read_title(page).startswith("(0)")
    version = find_main(factory)
    busy = describe_unfinished("Outside")
    assert read_card_of(page).endswith(f"{WARNINGS} Version to try: {version} {busy}")
    assert refuse(factory, logins, "approve", item) == (
        'The story "Outside" is not finished yet. You can answer when it has finished.'
    )

    # Its own question is the only one that counts now.
    run_to_the_end(factory, logins)
    assert ONE_QUESTION in read_home(factory)
    end_question(factory, logins, "Outside")
    assert ONE_QUESTION in read_home(factory)
    approve(factory, logins, find_item(factory))


@pytest.mark.parametrize("stop", ["killed", "Claude limit"])
def test_a_stop_in_the_last_step_leaves_one_card(factory, logins, monkeypatch, stop):
    """A stop loses the card or adds one, or the card counts as work."""
    script = {"architecture_record": [PASS, STILL_BUSY]}
    if stop == "Claude limit":
        use_claude(factory, monkeypatch, "architect")
        answer = {"say": [ANSWER]}
        limited = stop_at_limit(resetsAt=find_reset(3 * HOUR))
        script = {
            "architecture_check": [answer, answer],
            "architecture_record": [answer, limited, answer],
        }
    write_story_script(factory, **script)
    start_row(factory, logins, "First", "Second")
    if stop == "killed":
        stop_during(factory, logins, "architecture_record")
    else:
        run_to_the_end(factory, logins)
    assert list_final_cards(factory) == [], "A card before the last step was done"

    run_to_the_end(factory, logins)
    card = read_card(factory)
    assert ask_for_work(factory, logins) == "No work.\n"
    run_to_the_end(factory, logins)
    assert read_card(factory) == card


@pytest.mark.parametrize("merged", [2, 1])
def test_the_yes_names_the_version_until_the_next_merge(factory, logins, merged):
    """The version disappears with the card, or stays after it is out of date."""
    checks = [PASS, PASS if merged == 2 else ASK]
    finish_row(factory, logins, "First", "Second", architecture_check=checks)
    if merged == 1:
        end_question(factory, logins, "Second")
    approve(factory, logins, find_item(factory))

    stories = "2 stories" if merged == 2 else "1 story"
    line = say_yes_to(stories, find_main(factory))
    home = ShownPage(factory.config.status_page.read_text()).read_shown()
    assert f"{QUIET} {line} Factory health" in home
    assert list_final_cards(factory) == []

    outside = propose(factory, "Outside", body=describe(demoable=False))
    approve(factory, logins, outside)
    _, run_id = start_agent(factory, "Outside", "architect")
    limit = ClaudeLimit("five_hour", None)
    ledger.wait_for_limit(factory.runner, run_id, "Limit reached", limit)
    wait = r"Waiting for your 5 hour Claude limit .* The next try is after [^.]*\. "
    assert re.search(wait + re.escape(f"{line} Factory health"), read_home(factory))

    run_to_the_end(factory, logins)
    assert "You said yes to" not in read_home(factory)


def test_a_fix_brings_the_card_back_with_a_new_version(
    factory,
    logins,
    converse,  # noqa: F811
):
    """The open row blocks its own fix, or the old number approves the new version."""
    fix = describe_proposal("story", "Fix", NEW_BODY)
    finish_row(factory, logins, "First", "Second", planning=[reply(fix)])
    old_item, old_version = find_item(factory), find_main(factory)

    assert "waiting for your approval" in converse("Something is wrong")[-1]
    [proposal] = factory.read("select id from factory.proposal where state = 'pending'")
    approve(factory, logins, f"p{proposal['id']}")
    run_to_the_end(factory, logins)
    pass_demo(factory, logins, "Fix")

    version = find_main(factory)
    assert version != old_version
    card = read_card(factory)
    assert f"Version to try: {version} " in card
    assert list_stories_on(card) == "1. First 2. Second Also in this version: Fix"
    new_item = find_item(factory)
    assert new_item != old_item
    assert refuse(factory, logins, "approve", old_item)
    assert read_card(factory) == card
    approve(factory, logins, new_item)
    assert say_yes_to("2 stories", version) in read_home(factory)


def test_a_second_row_is_told_to_wait_for_your_yes(factory, logins):
    """A refused row doesn't say that the open one only needs your yes."""
    finish_row(factory, logins, "First", "Second")
    later = [propose(factory, "Third"), propose(factory, "Fourth")]

    refusal = refuse(factory, logins, "row", *later)

    assert re.search(r"\byes\b", refusal), refusal
    approve(factory, logins, find_item(factory))
    approve_row(factory, logins, *later)
