"""Turns the owner's hidden examples into tests, and runs them on merged code.

Neither the examples nor their results go into a verdict, a job or a commit,
because the test writer and the lead can read those.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from factory import ledger
from factory.agent_runs import describe_command, listen
from factory.checks import install, open_workspace, run_tests
from factory.config import Config
from factory.processes import (
    LimitReached,
    UnusableAnswer,
    parse_verdict,
    run_agent,
)
from factory.reports import UnreadableReport, list_broken
from factory.workspace import Workspace, find_commit

FOLDER = "tests/examples"


def check_examples(
    connection: psycopg.Connection,
    config: Config,
    epic: str,
    show: Callable[[str], None],
) -> None:
    """Write the tests that are missing, and run the ones the owner confirmed."""
    epic_id = ledger.find_entity(connection, "epic", epic)
    examples = ledger.list_examples(connection, epic_id)
    if not examples:
        show(f'"{epic}" has no examples. Add some with factory add-example.')
        return
    commit = find_commit(config.repository, config.base_ref)
    # Not a story's folder, so no other agent ever works where these tests were.
    workspace = open_workspace(config, f"examples-{epic_id}")
    try:
        for example in examples:
            workspace.reset(commit)
            install(config, workspace)
            if example["test"] is None:
                show(_write_test(connection, config, workspace, example))
            elif example["confirmed_by_id"] is None:
                show(f"e{example['id']}: its test is waiting for you to confirm it")
            else:
                show(_run_test(connection, config, workspace, example, commit))
    finally:
        workspace.remove()


def _write_test(
    connection: psycopg.Connection,
    config: Config,
    workspace: Workspace,
    example: dict[str, Any],
) -> str:
    settings = config.agents["examiner"]
    path = _name_test(example)
    run_id = ledger.start_run(
        connection,
        agent_id=ledger.find_entity(connection, "agent", "examiner"),
        subject_id=example["epic_id"],
        stage="demo",
        tool=settings.tool,
        model=settings.model,
        billing=settings.billing,
    )
    task = {
        "example": example["outcome"],
        "write_to": path,
        "refusal_reason": example["refusal_reason"],
    }
    command = describe_command(
        config, "examiner", run_id, workspace.path, workspace.process_file
    )
    try:
        answer = run_agent(command, task, parse_verdict, listen(connection, run_id))
    except (LimitReached, UnusableAnswer) as problem:
        outcome = "killed" if isinstance(problem, LimitReached) else "failed"
        ledger.finish_run(connection, run_id, outcome, str(problem))
        return f"e{example['id']}: no test was written. {problem}"
    test = workspace.path / path
    if answer.verdict != "passed" or not test.is_file():
        ledger.finish_run(connection, run_id, "failed", answer.reason)
        return f"e{example['id']}: no test was written. {answer.reason}"
    ledger.store_example_test(connection, example["id"], run_id, test.read_text())
    ledger.finish_run(connection, run_id, "succeeded")
    return f"e{example['id']}: a test is ready for you to confirm"


def _run_test(
    connection: psycopg.Connection,
    config: Config,
    workspace: Workspace,
    example: dict[str, Any],
    commit: str,
) -> str:
    path = _name_test(example)
    test = workspace.path / path
    test.parent.mkdir(parents=True, exist_ok=True)
    test.write_text(example["test"])
    try:
        result, cases = run_tests(config, workspace, [path])
        passed = result.exit_code == 0 and any(c.outcome == "passed" for c in cases)
        detail = "Passed" if passed else "\n".join(list_broken(cases)) or result.output
    except UnreadableReport as problem:
        passed, detail = False, str(problem)
    ledger.record_example_result(connection, example["id"], commit, passed, detail)
    return f"e{example['id']}: {'passed' if passed else 'FAILED'}"


def _name_test(example: dict[str, Any]) -> str:
    return str(Path(FOLDER) / f"test_example_{example['id']}.py")
