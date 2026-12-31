"""What happens in each stage of a story. Agents do the work, this code judges it."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from factory import ledger
from factory.agent_runs import ask_agent
from factory.checks import (
    install,
    run_github_command,
    run_project_command,
    run_tests,
)
from factory.github import CHECKS_FAILED
from factory.ledger import NextJob, Result
from factory.processes import CommandResult
from factory.reports import (
    NO_TEST_FAILS,
    UnreadableReport,
    explain_bad_first_failure,
    list_broken,
)
from factory.size_answer import find_requested_change, tell_lead, tell_reviewer
from factory.step import (
    NO_FIX_ROUNDS_LEFT,
    CannotContinue,
    Step,
    ask_owner,
    block,
    send_back,
)
from factory.workspace import contains_commit, find_unchanged_branch

GITHUB_FAILED_TOO = "GitHub's checks failed too. This is what they said:"


def check_architecture(step: Step) -> Result:
    answer = ask_agent(step, "architect").answer
    if answer.verdict != "passed":
        return ask_owner(step, answer)
    return Result(
        "passed",
        answer.reason,
        in_short=answer.in_short,
        notes=answer.problems,
        commit_sha=step.start_commit,
        next_job=NextJob("test_writing", 0),
    )


def write_tests(step: Step) -> Result:
    has_passed = _has_passed_on_github(step)
    already_passing = set() if has_passed else _confirm_tests_pass(step, [])
    work = ask_agent(step, "test_writer")
    if work.answer.verdict != "passed":
        return ask_owner(step, work.answer)
    if not work.changes:
        return _send_tests_back(step, ["No test was written"])
    commit = step.workspace.commit(f"Test: {step.context['story_name']}")
    locked = step.workspace.hash_files(work.changes)
    if not locked:
        # Files were only deleted. With none to name, all existing tests would run.
        return _refuse_tests(step, [NO_TEST_FAILS], commit)
    if has_passed:
        already_passing = _confirm_older_versions_pass(step, commit)
    try:
        _, cases = run_tests(step.config, step.workspace, list(locked))
    except UnreadableReport as problem:
        return _refuse_tests(step, [str(problem)], commit)
    problems = explain_bad_first_failure(cases, already_passing) + _lint(step)
    if problems:
        return _refuse_tests(step, problems, commit)
    return Result(
        "passed",
        "The new tests fail because the behavior is missing",
        evidence={
            "locked_tests": locked,
            "must_pass": sorted({case.name for case in cases}),
        },
        explanation=work.answer.reason,
        in_short=work.answer.in_short,
        notes=work.answer.problems,
        commit_sha=commit,
        next_job=NextJob("building", 0),
    )


def build(step: Step) -> Result:
    work = ask_agent(step, "lead", **tell_lead(step.context["verdicts"]))
    if work.answer.verdict != "passed":
        return ask_owner(step, work.answer)
    if not work.changes:
        return send_back(
            step, "building", "The lead changed nothing", [], step.start_commit
        )
    commit = step.workspace.commit(f"Build: {step.context['story_name']}")
    problems = _find_build_problems(step)
    if problems:
        return send_back(
            step, "building", "The build doesn't pass its checks", problems, commit
        )
    config = step.config
    changed_lines = step.workspace.count_changed_lines(
        config.base_ref, config.uncounted_files
    )
    sizes = run_project_command(
        config, step.workspace, config.commands.warn_about_sizes
    )
    evidence = {"changed_lines": changed_lines, "size_warnings": sizes.output}
    asked_before = step.find_evidence("asked_about_size")
    if changed_lines > config.max_changed_lines and not asked_before:
        return Result(
            "waiting_on_owner",
            f"The change is {changed_lines} lines. Approve to keep it as one story, "
            "or decline to end the story here and split it.",
            evidence=evidence | {"asked_about_size": True},
            explanation=work.answer.reason,
            in_short=work.answer.in_short,
            notes=work.answer.problems,
            commit_sha=commit,
            stage_if_approved="reviewing",
        )
    return Result(
        "passed",
        "All tests, the linter and the format check pass",
        evidence=evidence,
        explanation=work.answer.reason,
        in_short=work.answer.in_short,
        notes=work.answer.problems,
        commit_sha=commit,
        next_job=NextJob("reviewing", step.fix_round),
    )


def review(step: Step) -> Result:
    verdicts = step.context["verdicts"]
    is_handed_over = step.find_evidence("change_handed_over")
    if find_requested_change(verdicts) is not None and not is_handed_over:
        return _hand_change_to_lead(step)
    # Opened first, so that GitHub tests the commit while the reviewer reads it. The
    # next step opens it again, and blocks the story if that fails too.
    opened = _open_pull_request(step)
    diff = step.workspace.diff(step.config.base_ref)
    details = tell_reviewer(verdicts) | _tell_since_last_review(step)
    answer = ask_agent(step, "reviewer", diff=diff, **details).answer
    if answer.verdict == "ask_owner":
        return ask_owner(step, answer)
    if answer.verdict == "failed":
        # Without a pull request, GitHub has nothing to test.
        found_by_github = _list_github_failures(step) if opened.exit_code == 0 else []
        return send_back(
            step,
            "building",
            answer.reason,
            answer.problems + found_by_github,
            step.start_commit,
            answer.in_short,
        )
    return Result(
        "passed",
        answer.reason,
        in_short=answer.in_short,
        notes=answer.problems,
        commit_sha=step.start_commit,
        next_job=NextJob("demo", step.fix_round),
    )


def prepare_demo(step: Step) -> Result:
    opened = _open_pull_request(step)
    if opened.exit_code != 0:
        raise CannotContinue(f"Opening the pull request failed: {opened.output}")
    checked = _check_pull_request(step)
    if checked.exit_code == CHECKS_FAILED:
        return send_back(
            step,
            "building",
            "The pull request's checks failed",
            [checked.output],
            step.start_commit,
        )
    if checked.exit_code != 0:
        raise CannotContinue(
            f"The pull request's checks gave no result: {checked.output}"
        )
    story = step.context["story"]
    evidence = {
        "before": story["before"],
        "after": story["after"],
        "pull_request": (opened.output.splitlines() or [""])[-1],
    }
    if story["demoable"]:
        return Result(
            "waiting_on_owner",
            "Ready to demo. Approve to merge, or decline to send it back.",
            evidence=evidence,
            commit_sha=step.start_commit,
            stage_if_approved="merging",
            stage_if_declined="building",
        )
    return Result(
        "passed",
        "Nothing to demo, so it can merge",
        evidence=evidence,
        commit_sha=step.start_commit,
        next_job=NextJob("merging", step.fix_round),
    )


def merge(step: Step) -> Result:
    repository, base_ref = step.config.repository, step.config.base_ref
    # A runner killed right after merging comes back here with nothing to do.
    if not contains_commit(repository, base_ref, step.start_commit):
        merged = _run_github(step, step.config.commands.merge)
        if merged.exit_code != 0:
            raise CannotContinue(f"Merging failed: {merged.output}")
        if not contains_commit(repository, base_ref, step.start_commit):
            raise CannotContinue(f"The merge command didn't merge into {base_ref}")
    return Result(
        "passed",
        f"Merged into {base_ref}",
        commit_sha=step.start_commit,
        next_job=NextJob("architecture_record", 0),
    )


def record_architecture(step: Step) -> Result:
    answer = ask_agent(step, "architect").answer
    if answer.verdict != "passed":
        return ask_owner(step, answer)
    step.workspace.forget_refused()
    step.workspace.remove()
    return Result(
        "passed",
        answer.reason,
        in_short=answer.in_short,
        notes=answer.problems,
        commit_sha=step.start_commit,
    )


STAGES: dict[str, Callable[[Step], Result]] = {
    "architecture_check": check_architecture,
    "test_writing": write_tests,
    "building": build,
    "reviewing": review,
    "demo": prepare_demo,
    "merging": merge,
    "architecture_record": record_architecture,
}


def answer_rejected_run(step: Step, reason: str) -> Result:
    """Count a rejected run as a round. Agents that only read have no rounds."""
    if step.stage in ("test_writing", "building"):
        return send_back(step, step.stage, reason, [], step.start_commit)
    return block(step, reason)


def _hand_change_to_lead(step: Step) -> Result:
    # The ledger sends every approved size to the review, so the way back starts here.
    # The owner's own request is not a failed check, so it uses no fix round.
    return Result(
        "failed",
        "The owner's change goes to the lead before the review",
        evidence={"change_handed_over": True},
        commit_sha=step.start_commit,
        next_job=NextJob("building", 0),
    )


def _tell_since_last_review(step: Step) -> dict[str, Any]:
    """Return what the reviewer's task adds if it reviewed an earlier commit."""
    reviews = ledger.list_reviews(step.connection, step.story_id)
    last = next(filter(_is_finished_review, reviews), None)
    if last is None or last["commit_sha"] == step.start_commit:
        return {}
    problems = [
        problem
        for problem in last["evidence"].get("problems", [])
        # With the line break, because the reviewer may quote these words.
        if not problem.startswith(f"{GITHUB_FAILED_TOO}\n")
    ]
    changes = step.workspace.diff(last["commit_sha"])
    return {"since_last_review": {"your_problems": problems, "changes": changes}}


def _is_finished_review(verdict: dict[str, Any]) -> bool:
    """Tell a review that passed or failed from a blocked one or a question."""
    return verdict["result"] in ("passed", "failed") or (
        verdict["result"] == "waiting_on_owner"
        and verdict["reason"].endswith(NO_FIX_ROUNDS_LEFT)
    )


def _open_pull_request(step: Step) -> CommandResult:
    """Push the story's commit, and open a pull request if none is open."""
    return _run_github(step, step.config.commands.open_pull_request)


def _check_pull_request(step: Step) -> CommandResult:
    """Wait for GitHub's checks of the story's commit."""
    return _run_github(step, step.config.commands.check_pull_request)


def _list_github_failures(step: Step) -> list[str]:
    """Wait for GitHub, and return what the lead must know besides the review."""
    checked = _check_pull_request(step)
    # A missing result is no problem here, because the next commit is tested anew.
    if checked.exit_code != CHECKS_FAILED:
        return []
    return [f"{GITHUB_FAILED_TOO}\n{checked.output}"]


def _run_github(step: Step, command: list[str]) -> CommandResult:
    return run_github_command(
        step.config, step.workspace, command, step.context["story_name"]
    )


def _refuse_tests(step: Step, problems: list[str], commit: str) -> Result:
    """Send checked tests back, and keep them to be corrected."""
    # Before the result is recorded, so the ledger never names a commit that is gone.
    step.workspace.keep_refused(commit)
    result = _send_tests_back(step, problems)
    return replace(result, evidence=result.evidence | {"refused_commit": commit})


def _send_tests_back(step: Step, problems: list[str]) -> Result:
    return send_back(
        step,
        "test_writing",
        "The new tests don't prove the behavior is missing",
        problems,
        step.start_commit,
    )


def _has_passed_on_github(step: Step) -> bool:
    """Say whether the ledger shows that exactly these files passed on GitHub."""
    branch = find_unchanged_branch(step.config.repository, step.start_commit)
    return branch is not None and ledger.has_passed_on_github(step.connection, branch)


def _confirm_older_versions_pass(step: Step, commit: str) -> set[str]:
    """Run the test files that were edited, with all files as before the step."""
    edited = step.workspace.list_edited(step.start_commit)
    if not edited:
        return set()
    # The new tests leave the workspace for this run, so a stop would lose them.
    step.workspace.replace_unfinished(commit)
    step.workspace.reset(step.start_commit)
    passing = _confirm_tests_pass(step, edited)
    step.workspace.reset(commit)
    return passing


def _confirm_tests_pass(step: Step, paths: list[str]) -> set[str]:
    """Return the names of the existing tests that pass, in these files or in all."""
    try:
        result, cases = run_tests(step.config, step.workspace, paths)
    except UnreadableReport as problem:
        raise CannotContinue(f"The existing tests did not run: {problem}") from problem
    # Test tools report an error when a new project has no tests yet.
    if list_broken(cases) or (cases and result.exit_code != 0):
        raise CannotContinue(f"Existing tests fail before work starts: {result.output}")
    return {case.name for case in cases if case.outcome == "passed"}


def _find_build_problems(step: Step) -> list[str]:
    locked = step.find_evidence("locked_tests")
    if step.workspace.hash_files(list(locked)) != locked:
        return ["A locked test was changed"]
    try:
        install(step.config, step.workspace)
        result, cases = run_tests(step.config, step.workspace, [])
    except (CannotContinue, UnreadableReport) as problem:
        return [str(problem)]
    problems = list_broken(cases)
    passed = {case.name for case in cases if case.outcome == "passed"}
    missing = set(step.find_evidence("must_pass")) - passed
    problems += [f"{name} must pass and did not" for name in sorted(missing)]
    if result.exit_code != 0 and not problems:
        problems.append(f"The test command failed: {result.output}")
    return problems + _lint(step)


def _lint(step: Step) -> list[str]:
    commands = step.config.commands
    problems = []
    for name, command in (
        ("linter", commands.lint),
        ("format check", commands.check_format),
    ):
        result = run_project_command(step.config, step.workspace, command)
        if result.exit_code != 0:
            problems.append(f"The {name} failed: {result.output}")
    return problems
