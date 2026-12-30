"""The documents say what happens to interrupted work, in the approved words."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    ("failure", "what_happens"),
    [
        (
            "Runner killed",
            "On start it reads `job` and `job_event` and continues from the last "
            "recorded result. An unfinished run is marked killed. Its step starts "
            "again with the files the agent was allowed to change, and uses no fix "
            "round. At the fourth interruption of a step, it asks me.",
        ),
        (
            "Cost cap or time limit reached",
            "Run killed and recorded. Counts as a failed round. Time asleep doesn't "
            "count.",
        ),
        (
            "Answer does not match the schema, or input is unknown",
            "Rejected and recorded. One retry, then blocked. Only a missing or "
            "unusable `in_short` is let through. After a sleep, a missing answer "
            "counts as an interruption.",
        ),
    ],
    ids=["killed", "limit", "answer"],
)
def test_the_table_of_failures_has_the_approved_words(failure, what_happens):
    """The design still describes what happened before this story."""
    lines = (ROOT / "docs/v1.md").read_text().splitlines()
    assert f"| {failure} | {what_happens} |" in lines


def test_the_readme_has_the_command_and_the_promise():
    """The owner can't find the new command, or that a stop loses nothing."""
    readme = (ROOT / "README.md").read_text()
    assert "./factory check-work" in readme
    sentences = re.split(r"(?<=\.)\s+", " ".join(readme.split()))
    assert any(
        re.search("interrupted", sentence, re.IGNORECASE)
        and re.search(r"\b(kept|keeps?)\b", sentence)
        for sentence in sentences
    ), "No sentence says that interrupted work is kept"
