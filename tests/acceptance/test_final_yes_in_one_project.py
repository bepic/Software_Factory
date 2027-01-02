"""The card for the final yes looks only at the project Factory."""

import pytest
from final_yes import (
    ASK,
    ONE_QUESTION,
    PASS,
    approve,
    describe_answers,
    describe_not_yet,
    describe_unfinished,
    end_question,
    find_item,
    find_main,
    list_stories_on,
    read_card,
    refuse,
    say_yes_to,
)
from interruptions import run_to_the_end
from second_project import GARDEN_CODE, add_story_to
from story_rows import read_home
from test_not_yet import NOTE, say_not_yet
from two_projects import TwoProjects

from factory import ledger
from factory.workspace import run_git


@pytest.fixture
def projects(factory, logins, test_ledger):
    return TwoProjects(factory, logins, test_ledger.admin_address)


def merge_in_garden(factory, projects):
    """Build the only open story of Garden, and check that it was merged."""
    projects.garden.start()
    [story] = factory.read(
        "select finished, merged from factory.story_state where name = 'Far story'"
    )
    assert story == {"finished": True, "merged": True}


def test_work_in_garden_changes_nothing_on_the_card(factory, projects, logins):
    """A story of Garden holds the card back, is named on it, or brings a new one."""
    projects.build_row()
    card, item = read_card(factory), find_item(factory)
    questions = factory.read("select * from factory.final_question")

    add_story_to(factory, "Garden", "Far story")
    assert read_card(factory) == card
    assert "1 story is queued. 1 question waits for you." in read_home(factory)

    merge_in_garden(factory, projects)
    assert read_card(factory) == card
    assert ONE_QUESTION in read_home(factory)
    assert factory.read("select * from factory.final_question") == questions
    approve(factory, logins, item)


def test_a_new_card_names_the_newest_merge_of_factory(factory, projects, logins):
    """The card asks to try a version that is in the repo of Garden."""
    projects.build_row(architecture_check=[PASS, ASK])
    add_story_to(factory, "Garden", "Far story")
    merge_in_garden(factory, projects)

    end_question(factory, logins, "Second")

    card = read_card(factory)
    assert f"Version to try: {find_main(factory)} " in card
    assert list_stories_on(card) == "1. First 2. Second: ended, not in this version"


def test_a_not_yet_is_taken_while_garden_is_busy(factory, projects, logins):
    """A "not yet" is refused because of Garden, or the card then offers no yes."""
    projects.build_row()
    item = find_item(factory)
    add_story_to(factory, "Garden", "Far story")

    say_not_yet(factory, logins, item, NOTE)

    answered = f"{describe_answers(item)} {describe_not_yet(NOTE)}"
    assert read_card(factory).endswith(answered)


def test_a_story_of_factory_still_holds_the_card_back(factory, projects, logins):
    """Nothing holds the card back any more, or the older story of Garden is named."""
    projects.build_row()
    old_item = find_item(factory)
    add_story_to(factory, "Garden", "Far story")
    add_story_to(factory, "Factory", "Outside")

    assert read_card(factory).endswith(describe_unfinished("Outside"))
    assert "2 stories are queued. Nothing waits for you." in read_home(factory)
    for command in (["approve", old_item], ["decline", old_item, NOTE]):
        assert refuse(factory, logins, *command) == (
            'The story "Outside" is not finished yet. '
            "You can answer when it has finished."
        )

    merge_in_garden(factory, projects)
    run_to_the_end(factory, logins)
    card = read_card(factory)
    assert find_item(factory) != old_item
    assert f"Version to try: {find_main(factory)} " in card
    assert list_stories_on(card) == "1. First 2. Second Also in this version: Outside"


def test_the_version_stays_until_factory_merges_again(factory, projects, logins):
    """A merge in Garden takes the line away, or it stays after it is out of date."""
    projects.build_row()
    add_story_to(factory, "Garden", "Far story")
    item = find_item(factory)
    # Garden still has an unfinished story.
    approve(factory, logins, item)
    line = say_yes_to("2 stories", find_main(factory))
    assert line in read_home(factory)

    merge_in_garden(factory, projects)
    assert line in read_home(factory)

    add_story_to(factory, "Factory", "Outside")
    run_to_the_end(factory, logins)
    assert "You said yes to" not in read_home(factory)


def test_all_other_counts_still_cover_garden(factory, projects):
    """A question, a running, queued or blocked item of Garden is no longer counted."""
    projects.build_row()
    projects.garden.write_script(building=[GARDEN_CODE], architecture_check=[ASK])
    run_git(projects.garden.repository, "branch", "story-999")
    add_story_to(factory, "Garden", "Asking")
    projects.garden.start()
    for name in ("Running", "Queued"):
        add_story_to(factory, "Garden", name)
    ledger.claim_job(factory.runner, "me", project="Garden")

    # The card is the second question.
    assert (
        "1 story is running. 1 story is queued. 2 questions wait for you. "
        "1 thing is blocked."
    ) in read_home(factory)
