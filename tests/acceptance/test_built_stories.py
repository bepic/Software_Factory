"""A merged story of a row is called built until the final yes, and then merged."""

import re
import shutil
from importlib.resources import files

from final_yes import (
    ASK,
    BUILT,
    PASS,
    approve,
    end_question,
    find_item,
    find_question,
    list_cards,
    list_stories_on,
    read_card,
    tidy,
    write_story_script,
)
from interruptions import run_to_the_end
from project import Factory
from shown_page import ShownPage
from story_rows import approve_row, describe, propose, read_heading, start_row
from test_step_line import load_source, read_line
from test_story_opens_from_the_map import find_entry_id, find_row
from test_what_we_are_building import add

from factory import ledger
from factory.migrate import set_up_ledger

MEANING_OF_MERGED = "Merged means finished and part of your factory."
MEANING_OF_BUILT = (
    "Built means finished and in main, but not in the factory you use. That needs "
    "your final yes."
)
MERGED_IN_ROW = (
    "Factory: It is in main. The factory you use changes only after your final yes."
)
MERGED_OUTSIDE = "Factory: The change is now part of your factory."
# The last change to the ledger before rows needed a final yes.
BEFORE_FINAL_YES = "0009_row.sql"


def read_state(factory, name):
    """Return the state of a story on the map."""
    text = find_row(ShownPage(load_source(factory)), name).read_text()
    # The outcome of every story here is "Yes".
    return text.removeprefix("Story ").split(" Yes ")[0]


def read_opened(factory, name):
    page = ShownPage(load_source(factory))
    return page.read_shown(find_entry_id(page, name))


def read_section(factory, title):
    """Return the text of a section of the page."""
    page = ShownPage(load_source(factory))
    [section] = [
        page.parents[element]
        for element in page.elements
        if element.tag == "h2" and element.read_text().startswith(title)
    ]
    return section.read_text()


def add_outside(factory, logins, name, part_of_id=None):
    """Build a story that is in no row, as far as it goes without the owner."""
    body = describe(demoable=False)
    item = propose(factory, name, body=body, part_of_id=part_of_id)
    approve(factory, logins, item)
    run_to_the_end(factory, logins)


def test_all_stories_become_merged_with_the_yes(factory, logins):
    """A story claims to be in your factory too early, or only one changes."""
    write_story_script(factory, architecture_check=[PASS, ASK])
    start_row(factory, logins, "First", "Second")
    run_to_the_end(factory, logins)
    assert read_state(factory, "First") == BUILT
    approve(factory, logins, find_question(factory, "Second", "architecture_check"))
    run_to_the_end(factory, logins)

    names = ("First", "Second")
    for name in names:
        assert read_state(factory, name) == BUILT
        heading = read_heading(factory, name)
        assert BUILT in heading
        assert "merged" not in heading
        opened = read_opened(factory, name)
        assert MEANING_OF_BUILT in opened
        assert MEANING_OF_MERGED not in opened

    approve(factory, logins, find_item(factory))
    for name in names:
        assert read_state(factory, name) == "merged"
        assert f"Story {name} · merged " in read_heading(factory, name)
        opened = read_opened(factory, name)
        assert MEANING_OF_MERGED in opened
        assert MEANING_OF_BUILT not in opened


def test_an_effort_counts_built_stories_last(factory, logins):
    """An effort counts a story as merged that still needs your final yes."""
    effort_id = add(factory, "epic", "Lantern")
    write_story_script(factory, architecture_check=[PASS, ASK, PASS, ASK])
    add_outside(factory, logins, "Opener", effort_id)
    add_outside(factory, logins, "Lost", effort_id)
    end_question(factory, logins, "Lost")
    items = [
        propose(factory, name, part_of_id=effort_id)
        for name in ("First", "Second", "Third")
    ]
    approve_row(factory, logins, *items)
    run_to_the_end(factory, logins)
    find_question(factory, "Second", "architecture_check")

    assert (
        "5 stories in this effort 1 merged, 2 under way, 1 ended without merging, "
        f"1 {BUILT}. {MEANING_OF_MERGED}"
    ) in tidy(read_section(factory, "What we are building and why"))


def test_the_merge_step_in_a_row_does_not_claim_too_much(factory, logins):
    """The step says that your factory has changed, or changes for other stories."""
    write_story_script(factory)
    add_outside(factory, logins, "Outside")
    start_row(factory, logins, "First", "Second", demoable=False)
    run_to_the_end(factory, logins)

    for name in ("First", "Second"):
        assert read_line(factory, "merging", name) == MERGED_IN_ROW
    assert read_line(factory, "merging", "Outside") == MERGED_OUTSIDE


def test_changes_and_costs_say_merged_at_once(factory, logins):
    """The new word also replaces merged in the list of changes or the costs."""
    usage = {"usage": {"input_tokens": 9, "estimated_cost_usd": 0.5}}
    answer = {"verdict": "passed", "reason": "Fine", "problems": []}
    spend = {"say": [usage, {"answer": answer}]}
    write_story_script(factory, architecture_check=[spend])
    start_row(factory, logins, "First", "Second")
    run_to_the_end(factory, logins)
    assert read_state(factory, "First") == BUILT

    changes = read_section(factory, "Changed ")
    assert 'story "First": merging passed: Merged into main' in changes
    costs = read_section(factory, "Cost by story")
    assert re.search(r"\bMerged\b.* First 9 \$0\.50 \$0\.50\b", costs), costs


def approve_old_row(
    test_ledger, folder, monkeypatch, last_migration=BEFORE_FINAL_YES, demoable=False
):
    """Approve a row in an older ledger, and update it. Returns the owner's id."""
    old = folder / "old" / "migrations"
    old.mkdir(parents=True)
    for path in files("factory").joinpath("migrations").iterdir():
        if path.name.endswith(".sql") and path.name <= last_migration:
            shutil.copy(str(path), old)
    with monkeypatch.context() as patch:
        patch.setattr("factory.migrate.files", lambda _package: old.parent)
        set_up_ledger(test_ledger.admin_address, test_ledger.logins)
    with ledger.connect(test_ledger.logins.owner) as owner:
        person_id = ledger.register_entity(owner, "person", "Test owner")
        body = describe(demoable)
        items = []
        for name in ("First", "Second"):
            draft = ledger.Draft("story", name, body, "Needed")
            items.append(f"p{ledger.propose_as_person(owner, person_id, draft)}")
        owner.execute("select factory.approve_row(%s, %s)", [items, person_id])
    set_up_ledger(test_ledger.admin_address, test_ledger.logins)
    return person_id


def test_a_row_from_before_the_update_gets_no_card(test_ledger, tmp_path, monkeypatch):
    """An old row suddenly asks for a yes, or the update breaks the next row."""
    person_id = approve_old_row(test_ledger, tmp_path, monkeypatch)
    logins = test_ledger.logins
    with (
        ledger.connect(logins.runner) as runner,
        ledger.connect(logins.owner) as owner,
    ):
        factory = Factory(tmp_path, runner, owner, person_id)
        write_story_script(factory)
        run_to_the_end(factory, logins)

        assert list_cards(ShownPage(load_source(factory))) == []
        for name in ("First", "Second"):
            assert read_state(factory, name) == "merged"
            assert read_line(factory, "merging", name) == MERGED_OUTSIDE

        start_row(factory, logins, "Third", "Fourth", demoable=False)
        run_to_the_end(factory, logins)
        assert list_stories_on(read_card(factory)) == "1. Third 2. Fourth"
        assert read_state(factory, "First") == "merged"
        assert read_state(factory, "Third") == BUILT
