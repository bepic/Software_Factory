"""The README explains the final yes and its limits in plain words."""

import pytest
from test_interruption_documents import ROOT

# The words that one paragraph, or one list, needs to say each thing.
NEEDED = {
    "the card": ("row", "card", "version", "yes"),
    "no update while a row is open": ("row", "open", "update", "mac"),
    "no other stories": ("approve", "other stor", "row"),
    "exactly the version": ("yes", "update", "exactly", "version"),
    "a fix": ("fix", "approval", "demo", "locked test", "reviewer"),
    "taking a story out": ("by hand", "pull request", "revers", "next card"),
    "no test of the whole": ("row", "test", "whole"),
    "no stop for demos": ("row", "stop", "demo", "question"),
    "not yet": ("not yet", "factory decline r"),
}


@pytest.mark.parametrize("subject", NEEDED)
def test_the_readme_explains_the_final_yes(subject):
    """The owner can't read this limit of a row anywhere before relying on it."""
    text = (ROOT / "README.md").read_text().lower()
    paragraphs = [" ".join(paragraph.split()) for paragraph in text.split("\n\n")]
    assert any(
        all(word in paragraph for word in NEEDED[subject]) for paragraph in paragraphs
    ), f"No paragraph has all of these words: {NEEDED[subject]}"
