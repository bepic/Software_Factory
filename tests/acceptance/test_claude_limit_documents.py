"""The documents say what happens at a Claude limit, in the approved words."""

import pytest
from test_interruption_documents import ROOT


@pytest.mark.parametrize(
    ("section", "row"),
    [
        (
            "Failures",
            "| Claude limit reached | The runner records the wait and stops. After the "
            "reset, the step starts again as after an interruption. Without a reset "
            "time, the next try is 30 minutes later. It counts as an interruption only "
            "if the agent had used tokens. |",
        ),
        (
            "Data model",
            "| `limit_wait` | Each Claude limit that stopped a step: its kind, when it "
            "was hit, the reset time and the next try. |",
        ),
    ],
)
def test_the_design_has_the_approved_rows(section, row):
    """The design doesn't say what the factory does or stores at a limit."""
    design = (ROOT / "docs/v1.md").read_text()
    text = design.split(f"## {section}\n", 1)[1].split("\n## ", 1)[0]
    assert row in text.splitlines()


def test_the_readme_says_what_happens_at_a_limit():
    """The owner doesn't learn how to go on after a limit."""
    readme = " ".join((ROOT / "README.md").read_text().split())
    assert (
        "The interrupted work of the test writer and the lead is kept. "
        "At a Claude limit, the factory stops, and `./factory check-work` says until "
        "when it waits. After that, `./factory run` goes on with the same files."
    ) in readme
