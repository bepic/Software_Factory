from project import ADD, WRITE_TEST, say

from factory.runner import run_until_idle
from factory.workspace import run_git


def read_flags(factory):
    flags = factory.read("select * from factory.drift_flag where resolved_at is null")
    return [flag["detail"] for flag in flags]


def commit_on_branch(factory, branch):
    """Commit to a branch as someone outside the factory would."""
    folder = factory.folder / "by-hand"
    run_git(factory.repository, "worktree", "add", "--force", str(folder), branch)
    (folder / "extra.py").write_text("")
    run_git(folder, "add", "--all")
    run_git(folder, "commit", "--quiet", "--message", "By hand")
    run_git(factory.repository, "worktree", "remove", "--force", str(folder))


def test_a_story_that_goes_as_planned_raises_no_flags(story):
    story.run()
    run_until_idle(story.runner, story.config)

    assert story.read("select * from factory.drift_flag") == []


def test_a_rejected_build_leaves_no_mismatch(story):
    story.run(test_writing=[{}, {}])
    run_until_idle(story.runner, story.config)

    assert read_flags(story) == []


def test_trying_a_stopped_merge_again_raises_no_flags(story):
    working = story.config.commands.merge
    story.change_command("merge", ["no-such-command"])
    story.run()
    assert story.list_stages()[-1] == ("merging", 0, "blocked")

    story.change_command("merge", working)
    check_that_it_goes_on(story)


def test_writing_tests_again_after_a_question_raises_no_flags(story):
    story.run(test_writing=[say("ask_owner", "Which?"), WRITE_TEST])
    assert story.list_stages()[-1] == ("test_writing", 0, "waiting_on_owner")

    check_that_it_goes_on(story)


def check_that_it_goes_on(story):
    story.answer(approved=True)
    run_until_idle(story.runner, story.config)

    assert story.read("select * from factory.drift_flag") == []
    assert story.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_a_commit_made_by_hand_stops_the_story_until_it_is_gone(factory, story_id):
    factory.run()
    branch = f"story-{story_id}"
    commit_on_branch(factory, branch)
    factory.answer(approved=True)

    assert run_until_idle(factory.runner, factory.config) == 0
    assert "Move or delete the branch" in read_flags(factory)[0]

    run_git(
        factory.repository,
        "worktree",
        "remove",
        "--force",
        str(factory.config.worktrees / branch),
    )
    run_git(factory.repository, "branch", "-D", branch)
    run_until_idle(factory.runner, factory.config)

    assert read_flags(factory) == []
    assert run_git(factory.repository, "show", "main:calculator.py") == ADD


def test_a_story_merged_by_hand_is_flagged_until_it_is_approved(factory, story_id):
    factory.run()
    merge = ["merge", "--no-ff", "--no-edit", f"story-{story_id}"]
    run_git(factory.repository, *merge)

    run_until_idle(factory.runner, factory.config)
    assert "already has this story's work" in read_flags(factory)[0]

    factory.answer(approved=True)
    run_until_idle(factory.runner, factory.config)
    assert read_flags(factory) == []
    assert factory.list_stages()[-1] == ("architecture_record", 0, "passed")


def test_a_merge_that_git_lost_is_flagged(story):
    start = run_git(story.repository, "rev-parse", "main").strip()
    story.run()
    run_git(story.repository, "reset", "--hard", start)
    run_until_idle(story.runner, story.config)

    assert "says merged" in read_flags(story)[0]


def test_a_branch_without_a_story_is_flagged(factory):
    run_git(factory.repository, "branch", "story-999")
    run_until_idle(factory.runner, factory.config)

    assert read_flags(factory) == ["Branch story-999 belongs to no story"]
