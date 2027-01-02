"""The documents name the command that forgets a repo, and say when to use it."""

import re

from test_add_project_documents import read_design
from test_interruption_documents import ROOT


def test_the_readme_lists_the_command():
    """The owner finds the command only in a refusal."""
    assert './factory forget-repo "' in (ROOT / "README.md").read_text()


def test_the_design_says_when_to_forget_a_repo():
    """The owner isn't told that a wrong address or a new history is the reason."""
    before, found, after = read_design().partition("forget-repo")
    assert found, "docs/v1.md doesn't name forget-repo"
    nearby = before[-1000:] + after[:1000]
    assert "address" in nearby, "No word about a wrong first address"
    assert re.search("history|rewr", nearby), "No word about a rewritten history"
