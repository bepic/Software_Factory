"""The design explains projects where it describes the data model."""

import pytest
from test_interruption_documents import ROOT


@pytest.mark.parametrize(
    "needed",
    [
        "project belong goal decision story rule workstream proposal",
        "project new parent workstream",
    ],
    ids=["what belongs to a project", "how new work gets its project"],
)
def test_the_data_model_explains_projects(needed):
    """The design doesn't say what has a project, or where new work gets it."""
    design = (ROOT / "docs/v1.md").read_text().lower()
    section = design.split("## data model\n", 1)[1].split("\n## ", 1)[0]
    assert any(
        all(word in paragraph for word in needed.split())
        for paragraph in section.split("\n\n")
    ), f"No paragraph of the data model has all of these words: {needed}"
