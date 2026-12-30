"""The design says what the page counts as trouble."""

from test_interruption_documents import ROOT


def test_the_design_says_what_trouble_is():
    """The owner can't look up why a story has a mark."""
    design = " ".join((ROOT / "docs/v1.md").read_text().lower().split())
    assert "trouble" in design, "The design doesn't mention trouble"
    # From the first mention to the end of that section.
    text = design[design.index("trouble") :].split(" ## ", 1)[0]
    for word in ("sent back", "github", "cost limit", "interrupted", "blocked"):
        assert word in text, f"Trouble: {word!r} is missing"
    for word in ("size", "change", "demo", "question", "claude limit"):
        assert word in text, f"Not trouble: {word!r} is missing"
