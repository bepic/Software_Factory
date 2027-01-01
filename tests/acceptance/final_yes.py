"""Takes rows to their end with real merges, and reads the card for the final yes.

The version on the card comes from git. So these stories run through the whole factory,
with stand-in agents, instead of only changing their state in the ledger.
"""

import re

from interruptions import run_to_the_end
from project import run_command, say
from shown_page import ShownPage
from test_step_line import load_source

from factory.workspace import find_commit

TITLE = "Try these stories together"
WARNINGS = (
    "These stories are in main, but not in the factory you use. Don't update it "
    "before your yes. If a story was taken out of main by hand, don't approve this "
    "card. Wait for the next one."
)
BUILT = "built, waiting for your final yes"
QUIET = "Nothing is running. Nothing waits for you."
ONE_QUESTION = "Nothing is running. 1 question waits for you."
ASK = say("ask_owner", "Which one?")
PASS = {}
# More than any test here builds. Each story takes the next one.
MOST_STORIES = 6
TEST = """from pathlib import Path


def test_part():
    assert Path("part_{0}.txt").exists(), "Part {0} is missing"
"""


def write_story_script(factory, **script):
    """Let each story add a file of its own, unless its script says otherwise."""
    numbers = range(MOST_STORIES)
    tests = [
        {"write": {f"tests/acceptance/test_part_{number}.py": TEST.format(number)}}
        for number in numbers
    ]
    code = [{"write": {f"part_{number}.txt": "Done\n"}} for number in numbers]
    factory.write_script(**({"test_writing": tests, "building": code} | script))


def find_question(factory, name, stage):
    """Return the item of the step at which this story waits for the owner."""
    waiting = factory.read(
        "select job.id, job.stage, story.name from factory.job "
        "join factory.entity story on story.id = job.story_id "
        "where job.state = 'waiting_on_owner'"
    )
    assert [(job["name"], job["stage"]) for job in waiting] == [(name, stage)]
    return f"j{waiting[0]['id']}"


def approve(factory, logins, item):
    result = run_command(factory, logins, "approve", item)
    assert result.returncode == 0, f"{item} was not approved: {result.stderr}"


def refuse(factory, logins, *command):
    """Expect a readable refusal, and return its words."""
    result = run_command(factory, logins, *command)
    assert result.returncode != 0, f"This was not refused: {command}"
    assert "Traceback" not in result.stderr
    return result.stderr.strip()


def pass_demo(factory, logins, name):
    """Approve the demo of this story, and let the factory go on."""
    approve(factory, logins, find_question(factory, name, "demo"))
    run_to_the_end(factory, logins)


def end_question(factory, logins, name):
    """End the story that asks something at its first step."""
    item = find_question(factory, name, "architecture_check")
    result = run_command(factory, logins, "decline", item, "No")
    assert result.returncode == 0, f"{item} was not declined: {result.stderr}"


def find_main(factory):
    """Return the version of main as the page shows it."""
    return find_commit(factory.repository, "main")[:10]


def list_cards(page):
    """Return the entries of the page that ask for a final yes."""
    return [
        page.parents[element]
        for element in page.elements
        if element.tag == "h3" and element.read_text().startswith(TITLE)
    ]


def find_only_card(page):
    cards = list_cards(page)
    assert len(cards) == 1, f"{len(cards)} cards ask for a final yes, not one"
    return cards[0]


def read_card(factory):
    return read_card_of(ShownPage(load_source(factory)))


def read_card_of(page):
    """Return what the only card shows, with the numbers that a browser may add."""
    card = find_only_card(page)
    for numbered in [e for e in card.list_elements() if e.tag == "ol"]:
        rows = [child for child in numbered.children if not isinstance(child, str)]
        for number, row in enumerate(rows, 1):
            if not row.read_text().startswith(f"{number}."):
                row.children.insert(0, f"{number}. ")
    return tidy(page.read_shown(within=card))


def tidy(text):
    """Leave out the spaces that only come from reading elements one by one."""
    return re.sub(r" (?=[:.,])", "", text)


def find_item(factory):
    """Return the number that approves the only card, such as r212."""
    found = re.search(r"\bfactory approve (r\d+)\b", read_card(factory))
    assert found, "The card doesn't say how to approve it"
    return found[1]


def describe_answers(item):
    """Return the lines of a card that say how to answer it."""
    return (
        f"Yes: factory approve {item} "
        f'Not yet: factory decline {item} "what is wrong" '
        '"Not yet" keeps your note. No story ends, and nothing leaves main.'
    )


def describe_unfinished(*names):
    """Return the line of a card that can't be answered before these stories finish."""
    return f"This card waits for: {', '.join(names)}. You can answer after that."


def describe_not_yet(note):
    """Return what a card adds after the owner said "not yet" with this note."""
    return (
        f'Not yet. Your note: "{note}" This card gets a new number after the next '
        "story is merged. You can still say yes to this version."
    )


def list_lines_while_unfinished(note, *names):
    """Return the lines that end a card after "not yet" while stories are unfinished."""
    return [
        f'Not yet. Your note: "{note}"',
        describe_unfinished(*names),
        "This card gets a new number after the next story is merged.",
    ]


def list_stories_on(card):
    """Return the part of a card's text that lists the stories."""
    found = re.search(r"\d\d:\d\d (1\. .*?) These stories are in main,", card)
    assert found, f"The card lists no stories: {card}"
    return found[1]


def say_yes_to(stories, version):
    """Return the line that stands on the page after the final yes."""
    return (
        f"You said yes to {stories}. Update your factory to version {version}, and "
        "to nothing newer."
    )
