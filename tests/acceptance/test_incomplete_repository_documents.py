"""The documents say what a repo needs before the factory can work in it."""

import re

import pytest
from test_interruption_documents import ROOT

NEEDED = [
    "tests/",
    ".github/workflows/",
    "pull_request",
    "src/",
    "docs/",
    "STANDARDS.md",
    "pyproject.toml",
    "uv.lock",
    "ruff.toml",
    "pytest.ini",
    ".gitignore",
    "__pycache__/",
]


@pytest.mark.parametrize("document", ["docs/v1.md", "README.md"])
def test_the_document_lists_what_a_repo_needs(document):
    """The owner learns only from refusals what a new project's repo needs."""
    sections = re.split(r"\n#+ ", (ROOT / document).read_text())
    missing = [[name for name in NEEDED if name not in part] for part in sections]
    fewest = min(missing, key=len)
    assert fewest == [], f"No section has the whole list. The best one lacks {fewest}"


def test_the_table_of_failures_has_a_row_for_an_incomplete_repo():
    """The design doesn't say what happens when a repo lacks something."""
    failures = (ROOT / "docs/v1.md").read_text().split("\n## Failures\n")[1]
    rows = re.findall(r"^\| (.+?) \|", failures.split("\n## ")[0], re.MULTILINE)
    assert any(
        re.search(r"\brepo\b", row) and re.search(r"lack|miss|need|incomplete", row)
        for row in rows
    ), f"No row is about a repo that lacks something: {rows}"
