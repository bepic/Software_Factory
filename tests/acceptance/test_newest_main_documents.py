"""The design says when main is fetched."""

import re

from test_interruption_documents import ROOT


def test_the_design_says_when_main_is_fetched():
    """The design is silent about it, or a step of the list was changed for it."""
    design = (ROOT / "docs/v1.md").read_text()
    section = design.split("\n## How a story moves\n")[1].split("\n## ")[0]
    # The last point ends at the first empty line after it.
    steps, _, rest = section.partition("\n10. ")
    last_step, _, after = rest.partition("\n\n")
    assert "fetch" not in (steps + last_step).lower(), "The list was changed"

    sentences = re.split(r"(?<=\.)\s+", " ".join(after.lower().split()))
    needed = ("main", "fetch", "planner", "message", "first step")
    assert any(all(words in sentence for words in needed) for sentence in sentences), (
        f"No sentence after the list has all of these words: {needed}"
    )
