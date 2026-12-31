"""The design says when the pull request is opened, in the approved words."""

from pathlib import Path

import pytest

DESIGN = Path(__file__).parents[2] / "docs/v1.md"


def test_the_steps_of_a_story_have_the_approved_words():
    """The design still opens the pull request after the review."""
    text = " ".join(DESIGN.read_text().split())
    assert (
        " 6. The runner opens a pull request, so tests run there again while the "
        "**reviewer** compares the change with my goal and the criteria. If the "
        "reviewer rejects it, the runner waits for those tests, so that the lead gets "
        "both results. In a later review, the reviewer also gets its earlier problems "
        "and what changed since. 7. When the reviewer has passed it, the runner waits "
        "for what is left of those tests. 8. The runner captures"
    ) in text


@pytest.mark.parametrize(
    ("failure", "what_happens"),
    [
        (
            "Pull request tests fail",
            "Treated as a failed build round. If the reviewer rejects the same "
            "commit, both count as one round.",
        ),
        (
            "Pull request can't be opened",
            "The review goes on. The runner tries again after it, and blocks if that "
            "fails too.",
        ),
    ],
    ids=["tests fail", "not opened"],
)
def test_the_table_of_failures_has_the_approved_words(failure, what_happens):
    """The design leaves out what a failure on GitHub now leads to."""
    lines = DESIGN.read_text().splitlines()
    assert f"| {failure} | {what_happens} |" in lines
