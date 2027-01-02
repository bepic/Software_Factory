"""The design says how a project is added and removed."""

import pytest
from test_interruption_documents import ROOT


def read_design():
    return " ".join((ROOT / "docs/v1.md").read_text().split())


@pytest.mark.parametrize(
    ("command", "condition"),
    [("add-project", "remember"), ("remove-project", "propos")],
)
def test_the_design_explains_the_commands(command, condition):
    """The owner isn't told a command, or what must be true before it works."""
    before, found, after = read_design().lower().partition(command)
    assert found, f"docs/v1.md doesn't name {command}"
    # Factory's own repo must be remembered first, and any proposal keeps a project.
    nearby = before[-1000:] + after[:1000]
    assert condition in nearby, f"Nothing near {command} says what must be true before"


def test_the_design_has_no_old_limits():
    """The design still says that a project or a workstream can't be added."""
    design = read_design()
    assert "A second project can't be added yet" not in design
    assert "A new workstream gets the only project there is" not in design
