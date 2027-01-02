"""The documents show a project's settings file, and say what it can't change."""

import re
import tomllib
from textwrap import dedent

import pytest
from test_interruption_documents import ROOT

# The file from the story, word for word.
EXAMPLE = """project = "Garden"
uncounted_files = ["uv.lock", "tests/*"]

[commands]
install = ["uv", "sync", "--quiet"]
test = ["uv", "run", "pytest", "-n", "auto", "-c", "pytest.ini", "--junitxml={report}"]
lint = ["uv", "run", "ruff", "check", "--config", "ruff.toml"]
check_format = ["uv", "run", "ruff", "format", "--check", "--config", "ruff.toml"]

[agents.test_writer]
can_change = ["tests/acceptance/*"]
cannot_change = []

[agents.lead]
can_change = ["src/*", "tests/*", "docs/*", "README.md", "pyproject.toml", "uv.lock"]
cannot_change = []
"""


def test_the_readme_shows_the_example():
    """The refusals point to an example that is missing or lacks a setting."""
    readme = (ROOT / "README.md").read_text()
    blocks = re.findall(r"^ *```toml\n(.*?)^ *```", readme, re.DOTALL | re.MULTILINE)
    examples = [tomllib.loads(dedent(block)) for block in blocks]
    assert tomllib.loads(EXAMPLE) in examples, "No toml block has the example"


@pytest.mark.parametrize(
    "needed",
    ["project.toml factory.toml commands", "project.toml standards.md .github"],
    ids=["what belongs to a project", "what no project can open"],
)
def test_the_design_says_what_a_project_can_set(needed):
    """The design still reads as if one file held all settings and locks."""
    sections = (ROOT / "docs/v1.md").read_text().lower().split("\n## ")
    assert any(
        all(word in section for word in needed.split()) for section in sections
    ), f"No section of the design has all of these words: {needed}"
