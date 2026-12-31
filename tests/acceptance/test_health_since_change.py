"""The factory records its own changes, and the page says how it went after each.

recorded_changes.py says how these tests change the factory and read the page. The names
of changes and stories are made up, as in the story's examples. That the card stays as
it was without a recorded change is checked in test_factory_health.py.
"""

import re
from datetime import datetime

import pytest
from finished_stories import (
    AT_COST_LIMIT,
    AT_TIME_LIMIT,
    GOOD_RUN,
    add_blocked,
    add_finished,
    attempt,
)
from health_card import FOLD, TITLE, find_card, load_page, read_card
from recorded_changes import (
    CHANGES_FOLD,
    COST_LIMIT,
    NOT_IN_GIT,
    OPENING,
    InstalledFactory,
    add_stopped,
    add_stories,
    add_text,
    find_changes_fold,
    list_small_boxes,
    read_changes,
    read_changes_fold,
    read_older,
    read_row,
    read_story_name,
)
from test_interruption_documents import ROOT
from test_story_opens_from_the_map import shows_only
from test_story_path import add_story

from factory import ledger
from factory.ledger import Draft
from factory.status_page import show_time
from factory.workspace import find_commit

BROKEN = f"{TITLE} ! Broken since your last change "
LOWER_LIMIT = "Lower cost limit for the reviewer"
SHORTER = "Shorter instructions for the lead"


@pytest.fixture
def installed(factory, logins):
    return InstalledFactory(factory, logins)


@pytest.fixture
def seen(installed):
    """A factory whose page has the card, because a story has finished."""
    add_finished(installed.factory, "Older story")
    return installed


def list_change_names(installed):
    return [change.name for change in read_changes(load_page(installed.factory))]


def ask_about_first_step(factory, name):
    """Begin a story that then waits for the owner, and return the waiting job."""
    add_story(factory, name)
    again = {"stage_if_approved": "architecture_check"}
    attempt(factory, "waiting_on_owner", GOOD_RUN, **again)
    return factory.list_jobs()[-1]["id"]


def end_story(factory, job_id):
    ledger.answer_job(factory.owner, job_id, factory.person_id, False, "Not now")


def approve_story_without_demo(factory):
    body = {"criteria": ["Adds"], "demoable": False, "before": "No", "after": "Yes"}
    draft = Draft("story", "Add numbers", body, "Needed")
    proposal_id = ledger.propose_as_person(factory.owner, factory.person_id, draft)
    ledger.approve_proposal(factory.owner, proposal_id, factory.person_id)


def check_that_it_passed(factory):
    """Make sure the newest story ran to its end without being sent back."""
    query = "select reason, evidence from factory.verdict where result = 'failed'"
    problems = [verdict for verdict in factory.read(query) if verdict["evidence"]]
    last_stage = factory.list_stages()[-1]
    assert last_stage == ("architecture_record", 0, "passed"), str(problems)


def test_only_a_difference_from_the_newest_change_is_recorded(seen):
    """Each start adds a change, or going back to an earlier version adds none."""
    seen.run()
    seen.run()
    assert len(list_change_names(seen)) == 1

    add_text(seen.folder / "agents/lead.md", "Be brief.\n")
    seen.run()
    seen.run()
    names = list_change_names(seen)
    assert len(names) == 2
    assert names[0] == NOT_IN_GIT

    seen.install()
    seen.run()
    assert len(list_change_names(seen)) == 3


def test_a_change_to_the_page_or_to_other_files_does_not_count(seen):
    """A new look of the page or another document counts as a change."""
    seen.run()
    assert len(list_change_names(seen)) == 1

    add_text(seen.folder / "src/factory/status_page.py", "# A new look\n")
    for path in ("README.md", "STANDARDS.md", "start.sh", "docs/v1.md"):
        add_text(seen.folder / path, "# New\n")
    seen.run()
    assert len(list_change_names(seen)) == 1


def test_each_of_the_factorys_own_files_counts(seen):
    """A setting, an instruction, a package or an unknown file goes unnoticed."""
    seen.run()
    paths = [
        "factory.toml",
        "pyproject.toml",
        "uv.lock",
        "agents/examiner.md",
        "src/factory/runner.py",
        "src/factory/added_later.py",
    ]
    for number, path in enumerate(paths, 2):
        add_text(seen.folder / path, "# New\n")
        seen.run()
        assert len(list_change_names(seen)) == number, f"{path} doesn't count"


def test_the_name_is_that_of_the_pull_request_that_runs(seen):
    """A pull request is named that changed other files, or that isn't running yet."""
    seen.merge_pull_request(SHORTER)
    seen.merge_pull_request("Explain the factory", "docs/v1.md")
    seen.merge_pull_request("Larger boxes", "src/factory/status_page.py")
    seen.install()
    seen.merge_pull_request(LOWER_LIMIT)
    seen.run()

    assert list_change_names(seen) == [SHORTER]


def test_the_name_counts_what_else_arrived(seen):
    """Other changes are hidden, or commits inside a pull request are counted."""
    seen.update(SHORTER)
    seen.merge_pull_request("Ask less often", "src/factory/runner.py")
    seen.change_by_hand("Name the owner")
    seen.merge_pull_request("Explain the factory", "docs/v1.md")
    seen.update(LOWER_LIMIT)

    assert list_change_names(seen) == [f"{LOWER_LIMIT} and 2 more", SHORTER]


def test_the_factory_runs_when_the_name_cannot_be_looked_up(seen):
    """Damage in the project's history stops the factory, or loses the change."""
    first = find_commit(seen.repository, "main~1")
    (seen.repository / ".git/objects" / first[:2] / first[2:]).unlink()
    add_text(seen.folder / "agents/lead.md", "Be brief.\n")

    # The files fit no commit, so the search reaches the one that is gone.
    assert "Jobs done: 0" in seen.run()
    assert len(list_change_names(seen)) == 1


def test_a_change_is_recorded_before_the_first_step(installed):
    """A story counts towards the change before the one that it ran with."""
    factory = installed.factory
    add_finished(factory, "Older story")
    installed.update(SHORTER)
    approve_story_without_demo(factory)
    factory.write_script()
    installed.update(LOWER_LIMIT)
    check_that_it_passed(factory)

    page = load_page(factory)
    changes = [(change.name, change.marks) for change in read_changes(page)]
    assert changes == [(LOWER_LIMIT, "✓"), (SHORTER, "")]
    assert read_row(page) == "✓◆✓"


def test_a_story_belongs_to_the_change_before_its_first_step(installed):
    """A story counts by when it ended, or counts before it has ended."""
    factory = installed.factory
    waiting_job = ask_about_first_step(factory, "Late story")
    installed.update(LOWER_LIMIT)
    add_finished(factory, "New story")
    end_story(factory, waiting_job)
    add_blocked(factory, "Stuck")

    page = load_page(factory)
    assert " 1 story has run since your last change. " in read_card(page)
    assert read_row(page) == "◆✓✓"
    [change] = read_changes(page)
    assert change.marks == "✓"
    assert read_older(page)[0] == "✓"


@pytest.mark.parametrize(
    ("before", "after", "row", "line"),
    [
        (3, 0, "✓✓✓◆", "None has run since your last change."),
        (3, 2, "✓✓✓◆✓✓", "2 stories have run since your last change."),
        (1, 6, "◆✓✓✓✓✓", "6 stories have run since your last change."),
    ],
    ids=["none yet", "as in the example", "more than the row shows"],
)
def test_the_diamond_marks_the_last_change(installed, before, after, row, line):
    """The diamond stands at the wrong box, or only the stories in the row count."""
    add_stories(installed.factory, "Before", [0] * before)
    installed.update(LOWER_LIMIT)
    add_stories(installed.factory, "After", [0] * after)

    page = load_page(installed.factory)
    shown = min(before + after, 5)
    ran = f"{shown} of your last {shown} stories ran without trouble."
    assert read_card(page).startswith(f"{TITLE} ✓ Healthy {ran} {line} ")
    assert read_row(page) == row


def test_a_bad_day_reads_as_in_the_example(installed):
    """A sentence, the time or a story of the approved example is different."""
    factory = installed.factory
    add_stories(factory, "Before", [0] * 4)
    installed.update(SHORTER)
    add_stories(factory, "Between", [0] * 2)
    started = datetime.now().astimezone()
    installed.update(LOWER_LIMIT)
    ended = datetime.now().astimezone()
    names = ["Add numbers", "Subtract numbers", "Round numbers"]
    for name in names:
        add_stopped(factory, name)

    page = load_page(factory)
    assert read_card(page).startswith(
        f"{BROKEN}All 3 stories since then had trouble, each time at Review. "
        f"Before it, everything ran well. Last time: {COST_LIMIT} "
    ), read_card(page)
    assert read_row(page) == "✓✓◆!!!"
    assert read_changes_fold(page).startswith(f"{OPENING} ◆ {LOWER_LIMIT} since ")
    newest, earlier = read_changes(page)
    assert newest.marks == "!!!"
    assert newest.time in (show_time(started), show_time(ended))
    for name in names:
        assert f"{name}. Broke at: Review. {COST_LIMIT}" in newest.rest
    assert (earlier.name, earlier.marks, earlier.rest) == (SHORTER, "✓✓", "")
    assert read_older(page) == ("✓✓✓✓", "")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ([0, 1, 0], [1, 1, 1]),
        ([1, 1, 0, 0, 0, 0, 0], [1, 1, 1]),
        ([0, 0, 0], [1, 0, 1, 1]),
        ([0, 0, 0], [0, 0, 0, 1, 1, 1]),
    ],
    ids=[
        "one had trouble before",
        "older trouble is long ago",
        "one ran well since",
        "only the newest five count",
    ],
)
def test_it_is_broken_since_the_change(installed, before, after):
    """Old trouble or one good story hides that a change broke the factory."""
    add_stories(installed.factory, "Before", before)
    installed.update(LOWER_LIMIT)
    add_stories(installed.factory, "After", after)

    card = read_card(load_page(installed.factory))
    assert card.startswith(BROKEN), card


@pytest.mark.parametrize(
    ("before", "after", "quiet"),
    [
        ([0, 0, 0], [1, 1], 3),
        ([0, 0], [1, 1, 1], 2),
        ([0, 1, 1, 0, 0], [1, 1, 1], 2),
        ([0, 0, 0], [1, 1, 0, 0], 3),
        ([0, 0, 0], [1, 1, 1, 0, 0, 0], 3),
    ],
    ids=[
        "two stories since",
        "two stories before",
        "trouble before",
        "exactly half",
        "it runs well again",
    ],
)
def test_the_change_is_not_blamed_too_early(installed, before, after, quiet):
    """A change is blamed after too few stories, or for older or past trouble."""
    add_stories(installed.factory, "Before", before)
    installed.update(LOWER_LIMIT)
    add_stories(installed.factory, "After", after)

    card = read_card(load_page(installed.factory))
    assert card.startswith(
        f"{TITLE} ! Needs a look {quiet} of your last 5 stories ran without trouble. "
        f"{len(after)} stories have run since your last change. "
    ), card


def test_different_steps_are_counted(installed):
    """The steps are not told apart, or a good story hides the newest reason."""
    factory = installed.factory
    add_stories(factory, "Before", [0, 1, 0, 0, 0])
    installed.update(LOWER_LIMIT)
    add_stories(factory, "After", [1, 1])
    add_finished(factory, "Add numbers", has_trouble=True)
    add_finished(factory, "Good story")

    card = read_card(load_page(factory))
    assert card.startswith(
        f"{BROKEN}3 of 4 stories since then had trouble: Review 2, Build 1. "
        "Before it, 4 of 5 stories ran without trouble. Last time: "
        "The factory didn't accept the work, so it went back to the lead. "
    ), card


def test_the_lines_cover_five_stories_and_name_what_is_blocked(installed):
    """More than 5 stories count, an older reason is told, or a blocked one is lost."""
    factory = installed.factory
    add_stories(factory, "Before", [0] * 3)
    installed.update(LOWER_LIMIT)
    add_stories(factory, "After", [1] * 5)
    add_stopped(factory, "Add numbers", AT_COST_LIMIT, AT_TIME_LIMIT)
    add_blocked(factory, "Stuck")

    card = read_card(load_page(factory))
    assert card.startswith(BROKEN), card
    assert "All 5 stories since then had trouble, each time at Review. " in card
    assert "Last time: The reviewer reached its time limit and was stopped. " in card
    assert "1 thing is blocked now." in card
    assert "of your last" not in card
    assert "since your last change." not in card


def test_the_fold_is_closed_and_shows_the_newest_ten_changes(seen):
    """The fold is open or too long, in the wrong order, or a commit has no name."""
    for number in range(1, 12):
        seen.change_by_hand(f"Change {number}")
        seen.install()
        seen.run()

    page = load_page(seen.factory)
    assert "open" not in find_changes_fold(page).attributes
    inside = find_card(page).list_elements()
    summaries = [e.read_text() for e in inside if e.tag == "summary"]
    assert summaries == [CHANGES_FOLD, FOLD]
    changes = read_changes(page)
    assert [c.name for c in changes] == [f"Change {n}" for n in range(11, 1, -1)]
    assert {(c.marks, c.rest) for c in changes} == {("", "No story has finished.")}


def test_a_small_box_opens_its_story(installed):
    """A small box is missing, or leads to another story or to none."""
    factory = installed.factory
    add_stories(factory, "Before", [0, 1])
    installed.update(LOWER_LIMIT)
    add_stories(factory, "After", [1, 0])

    page = load_page(factory)
    boxes = list_small_boxes(page)
    found = {}
    for entry_id, mark in boxes:
        assert shows_only(page, entry_id), page.read_shown(entry_id)
        name = re.search(r"(Before|After) \d", read_story_name(page, entry_id))[0]
        found[name] = mark
    assert found == {"Before 1": "✓", "Before 2": "!", "After 1": "!", "After 2": "✓"}
    # The stories of the change come first.
    assert sorted(mark for _, mark in boxes[:2]) == ["!", "✓"]
    assert len(boxes) == 4


def test_only_the_newest_ten_older_stories_are_shown(installed):
    """The list never ends, or the page hides that there are more."""
    factory = installed.factory
    waiting_job = ask_about_first_step(factory, "Late story")
    for number in range(1, 11):
        add_finished(factory, f"Story {number:02}")
    installed.update(LOWER_LIMIT)
    says_more = re.compile(r"\b(10|ten|more|older)\b", re.IGNORECASE)
    marks, rest = read_older(load_page(factory))
    assert marks == "✓" * 10
    assert not says_more.search(rest), rest

    end_story(factory, waiting_job)
    page = load_page(factory)
    marks, rest = read_older(page)
    assert marks == "✓" * 10
    assert says_more.search(rest), f"Nothing says that there are more: {rest!r}"
    headings = [
        read_story_name(page, entry_id) for entry_id, _ in list_small_boxes(page)
    ]
    names = {re.search(r"Late story|Story \d\d", heading)[0] for heading in headings}
    assert names == {"Late story"} | {f"Story {number:02}" for number in range(2, 11)}


def test_a_name_cannot_add_markup(installed):
    """The title of a pull request or a story adds a picture to the page."""
    title = """<img src=x> "a" onclick='b' & <b>c</b>"""
    installed.update(title)
    add_stopped(installed.factory, title)

    page = load_page(installed.factory)
    [change] = read_changes(page)
    assert change.name == title
    assert f"{title}. Broke at: Review." in change.rest
    inside = find_card(page).list_elements()
    assert not [e for e in inside if e.tag == "img" or "onclick" in e.attributes]


def test_a_broken_factory_goes_on_and_no_agent_is_told(installed):
    """The factory stops by itself after a bad change, or tells its agents of it."""
    factory = installed.factory
    add_stories(factory, "Before", [0] * 3)
    installed.update(LOWER_LIMIT)
    add_stories(factory, "After", [1] * 3)
    assert read_card(load_page(factory)).startswith(BROKEN)

    approve_story_without_demo(factory)
    factory.write_script()
    installed.run()
    check_that_it_passed(factory)
    tasks = (factory.folder / "tasks.jsonl").read_text()
    for words in (LOWER_LIMIT, "last change", "since then"):
        assert words not in tasks


def test_the_design_describes_the_table_and_the_rule(runner):
    """The owner can't look up what is recorded, left out, or called broken."""
    design = (ROOT / "docs/v1.md").read_text()
    model = design.split("## Data model\n", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `(\w+)` \| (.*) \|$", model, re.MULTILINE)
    described = [name for name, text in rows if "fingerprint" in text.lower()]
    assert len(described) == 1, "No row is about the fingerprint of the factory's files"
    query = "select to_regclass(%s) is not null"
    assert runner.execute(query, [f"factory.{described[0]}"]).fetchone()[0]

    assert "status_page.py" in design, "The files that are left out are not listed"
    text = " ".join(design.lower().split())
    _, found, rule = text.partition("broken since your last change")
    assert found, "The rule is missing"
    rule = rule.split(" ## ", 1)[0]
    for word in ("half", "before", "stories"):
        assert word in rule, f"{word!r} is missing"
