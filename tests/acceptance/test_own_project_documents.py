"""The design says that a start of the factory is for one project."""

import re

import pytest
from test_interruption_documents import ROOT


@pytest.mark.parametrize(
    "needed",
    [r"\bstart.*\b(one|single) project", r"(?=.*\bgit\b)(?=.*\bproject).*\bonly\b"],
    ids=["a start is for one project", "the git check looks only at that project"],
)
def test_the_design_says_what_a_start_is_for(needed):
    """The design still reads as if a start were for every project."""
    design = (ROOT / "docs/v1.md").read_text().lower()
    # Each point of a list and each row of a table stands for itself.
    passages = re.split(r"\n\s*\n|\n(?=\s*(?:[-|]|\d+\.) ?)", design)
    found = [text for text in passages if re.search(needed, " ".join(text.split()))]
    assert found, f"No passage of the design matches {needed}"
