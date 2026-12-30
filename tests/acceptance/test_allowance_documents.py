"""The documents say that the factory keeps and shows the allowance."""

from test_interruption_documents import ROOT


def test_the_design_has_the_approved_row():
    """The design doesn't say that the ledger holds the allowance."""
    design = (ROOT / "docs/v1.md").read_text()
    text = design.split("## Data model\n", 1)[1].split("\n## ", 1)[0]
    row = (
        "| `allowance` | How full my 5 hour and weekly Claude allowance is, each time "
        "Claude reports it. |"
    )
    assert row in text.splitlines()


def test_the_readme_says_where_the_allowance_is():
    """The owner doesn't learn that the page shows the allowance."""
    readme = " ".join((ROOT / "README.md").read_text().split())
    assert (
        "It is written again after every step. At the top, it shows how full your "
        "Claude allowance was at the newest report."
    ) in readme
