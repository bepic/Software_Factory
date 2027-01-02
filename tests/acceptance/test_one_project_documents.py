"""The design says that planning, rows and the final yes stay in one project."""

from test_interruption_documents import ROOT

NEEDED = ("planner", "project", "row", "final yes")


def test_the_design_has_a_paragraph_on_planning_and_the_final_yes():
    """The design still reads as if planning and the card were about all projects."""
    design = (ROOT / "docs/v1.md").read_text().lower()
    paragraphs = [" ".join(part.split()) for part in design.split("\n\n")]
    # The table of the ledger has all these words, but in different rows.
    found = [
        text
        for text in paragraphs
        if not text.startswith("|") and all(word in text for word in NEEDED)
    ]
    assert found, f"No paragraph has all of these words: {NEEDED}"
