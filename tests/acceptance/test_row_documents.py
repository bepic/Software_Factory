"""The documents explain a row in the approved words."""

from test_interruption_documents import ROOT


def test_the_design_explains_a_row_after_a_single_approval():
    """The design still says that stories can only be approved one by one."""
    design = (ROOT / "docs/v1.md").read_text()
    paragraphs = [" ".join(part.split()) for part in design.split("\n\n")]
    [position] = [
        number
        for number, paragraph in enumerate(paragraphs)
        if paragraph.startswith("I approve with one command, `factory approve <id>`.")
    ]
    assert paragraphs[position + 1] == (
        "I can approve several new stories at once with `factory row <id> <id> ...`. "
        "A story in a row starts only when the one before it has finished or ended. "
        "Only one row can be open at a time."
    )


def test_the_design_says_that_no_story_in_a_row_waits_at_its_demo():
    """The design still lets every demoable story wait for the owner."""
    text = " ".join((ROOT / "docs/v1.md").read_text().split())
    assert (
        " 8. The runner captures before and after. A demoable story waits for my "
        "judgment. Others continue. In a row, no story waits here. Each goes into "
        "main, and I judge them together at the end. The factory I use doesn't change "
        "before that. At the end of an epic the hidden examples run before the demo. "
        "9. The runner merges"
    ) in text


def test_the_readme_lists_the_command():
    """The owner can't find the command where all others are listed."""
    commands = (ROOT / "README.md").read_text().split("\n## Run\n", 1)[1]
    lines = [" ".join(line.split()) for line in commands.split("```")[1].splitlines()]
    assert (
        "./factory row p12 p13 p14 # approve several stories, built in this order"
    ) in lines
