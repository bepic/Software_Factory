"""A story in a row goes on without a demo stop, and everything else still stops it."""

import pytest
from final_yes import (
    approve,
    find_item,
    find_question,
    list_cards,
    list_stories_on,
    pass_demo,
    read_card,
    write_story_script,
)
from interruptions import run_to_the_end
from project import Factory, say
from shown_page import ShownPage
from story_rows import find_story, start_row
from test_built_stories import approve_old_row
from test_open_step import read_attempts
from test_row_order import ALL_PASSED, list_claims, list_story_stages
from test_step_line import load_source, read_line

from factory import ledger

TRY_IT_LATER = "Factory: You try it at the end, together with the rest of the row."
RECORDED = "In a row, the demo comes at the end, so it can merge"
PULL_REQUEST = "https://github.com/a/b/pull/"
# The checks fail once, and pass from then on. With the exit code 1, factory-github
# says that they failed.
FAIL_ONCE = 'test -e "$0" || { touch "$0"; echo "One sum is wrong"; exit 1; }'


def read_demo_evidence(factory, story_id):
    """Return what the ledger keeps of the only demo step of a story."""
    [verdict] = factory.read(
        "select evidence from factory.verdict "
        "join factory.job on job.id = verdict.job_id "
        f"where job.stage = 'demo' and job.story_id = {story_id}"
    )
    return verdict["evidence"]


def test_the_demo_step_says_that_you_try_it_at_the_end(factory, logins):
    """The step says that there was nothing to try, or loses its pull request."""
    write_story_script(factory)
    # Gives each branch a pull request of its own.
    command = ["sh", "-c", f'echo "{PULL_REQUEST}$0"', "{branch}"]
    factory.change_command("open_pull_request", command)
    start_row(factory, logins, "First", "Second")
    run_to_the_end(factory, logins)

    for name in ("First", "Second"):
        assert read_line(factory, "demo", name) == TRY_IT_LATER
        [attempt] = read_attempts(factory, "demo", name)
        assert RECORDED in attempt
        story_id = find_story(factory, name)
        address = f"{PULL_REQUEST}story-{story_id}"
        kept = {"before": "No", "after": "Yes", "pull_request": address}
        assert kept.items() <= read_demo_evidence(factory, story_id).items()


def test_a_large_story_in_a_row_still_asks(factory, logins):
    """Without the demo stop, a story over the size limit also goes on by itself."""
    write_story_script(factory)
    object.__setattr__(factory.config, "max_changed_lines", 0)
    start_row(factory, logins, "First", "Second")

    for name in ("First", "Second"):
        run_to_the_end(factory, logins)
        approve(factory, logins, find_question(factory, name, "building"))
    run_to_the_end(factory, logins)
    assert list_stories_on(read_card(factory)) == "1. First 2. Second"


@pytest.mark.parametrize("failed", ["reviewing", "demo"])
def test_a_failed_check_in_a_row_is_repaired_first(factory, logins, failed):
    """A story in a row is merged although its review or GitHub's tests failed."""
    repair = {"write": {"repair.txt": "Done\n"}}
    first, second = [{"write": {f"part_{number}.txt": "Done\n"}} for number in range(2)]
    script = {"building": [first, repair, second]}
    if failed == "reviewing":
        script["reviewing"] = [say("failed", problems=["One sum is wrong"])]
    else:
        marker = str(factory.folder / "has_failed")
        factory.change_command("check_pull_request", ["sh", "-c", FAIL_ONCE, marker])
    write_story_script(factory, **script)
    start_row(factory, logins, "First", "Second")
    run_to_the_end(factory, logins)

    steps = [stage for stage, _ in ALL_PASSED]
    until_failure = ALL_PASSED[: steps.index(failed)]
    from_repair = ALL_PASSED[steps.index("building") :]
    expected = [*until_failure, (failed, "failed"), *from_repair]
    assert list_story_stages(factory, "First") == expected
    assert list_story_stages(factory, "Second") == ALL_PASSED
    # The second story waited until the first was repaired and merged.
    assert list_claims(factory) == ["First"] * len(expected) + ["Second"] * 7


@pytest.mark.parametrize("last_migration", ["0009_row.sql", "0010_final_yes.sql"])
def test_only_a_row_from_before_the_update_keeps_its_demos(
    test_ledger, tmp_path, monkeypatch, last_migration
):
    """The update takes the demos from an older row, or leaves them in the next one."""
    person_id = approve_old_row(
        test_ledger, tmp_path, monkeypatch, last_migration, demoable=True
    )
    logins = test_ledger.logins
    with (
        ledger.connect(logins.runner) as runner,
        ledger.connect(logins.owner) as owner,
    ):
        factory = Factory(tmp_path, runner, owner, person_id)
        write_story_script(factory)
        run_to_the_end(factory, logins)
        # Each of these fails if the story doesn't wait at its demo.
        pass_demo(factory, logins, "First")
        pass_demo(factory, logins, "Second")
        if last_migration == "0009_row.sql":
            assert list_cards(ShownPage(load_source(factory))) == []
        else:
            assert list_stories_on(read_card(factory)) == "1. First 2. Second"
            approve(factory, logins, find_item(factory))

        start_row(factory, logins, "Third", "Fourth")
        run_to_the_end(factory, logins)
        assert list_stories_on(read_card(factory)) == "1. Third 2. Fourth"
