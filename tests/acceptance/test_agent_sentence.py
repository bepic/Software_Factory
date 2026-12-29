"""An agent's own sentence about its work, the `in_short` of its answer, is shown.

Real stories run here with stand-in agents. test_step_line.py explains where the line
of a step is, and covers the factory's own sentences. The answers have the fields that
the story and src/factory/agents/events.py name.
"""

import json
import re
from pathlib import Path

import pytest
from project import ADD, WRITE_CODE, WRITE_TEST, say
from shown_page import ShownPage
from test_agent_explanation import write_calculator
from test_examples import GOOD_TEST, check, epic, read_example  # noqa: F401
from test_step_line import (
    NONE_LEFT,
    OTHER_QUESTION,
    WENT_WRONG,
    find_step,
    load_source,
    read_line,
)
from test_story_opens_from_the_map import find_entry_id
from test_translators import (
    CLAUDE,
    VERDICT,
    claude_result,
    opencode_text,
    run_translator,  # noqa: F401
)

from factory.runner import run_until_idle

DESCRIPTION = (
    "One sentence for the owner, who doesn't read code: what you did or found, and "
    "what it means for them. If you didn't pass it, say why. At most 140 characters. "
    "No names of files, functions or tests."
)
AGENTS = {
    "architecture_check": "Architect",
    "test_writing": "Test writer",
    "building": "Lead",
    "reviewing": "Reviewer",
    "architecture_record": "Architect",
}
SENTENCES = {
    "architecture_check": "Sums fit with all you decided.",
    "test_writing": "I check one small sum that you would try first.",
    "building": "You can now add two numbers.",
    "reviewing": "Sums do what you asked for.",
    "architecture_record": "I noted that the project can add.",
}
FIRST = "I found <i>one</i> gap & ask if you mind it."
SECOND = "The gap is <b>gone</b> & nothing else is in your way."
# Without a period, so that each test can choose the length.
LONG = "Déjà vu: " + "all sums add up. " * 7 + "They really"
ENDINGS = "py md sql toml json html css js yml yaml sh txt lock".split()
USABLE = {
    "one character": "!",
    "140 characters": f"{LONG}.",
    "spaces at its ends": f"   {LONG}.   ",
    "signs that are not code": "Sums (the small ones) work: 1.5 + 2, e.g. at home.",
    "a longer ending": "I looked at a page about .python and .mdx today.",
}
UNUSABLE = {
    "missing": {},
    "nothing": {"in_short": None},
    "a number": {"in_short": 5},
    "a list": {"in_short": ["Sums work."]},
    "empty": {"in_short": ""},
    "only spaces": {"in_short": "   "},
    "141 characters": {"in_short": f"{LONG}!."},
    "two lines": {"in_short": "Sums work.\nI checked."},
    "a tab": {"in_short": "Sums\twork."},
    "a null character": {"in_short": "Sums\0work."},
    "a backtick": {"in_short": "The `sum` works."},
    "an underscore": {"in_short": "The small_sum works."},
    "a call": {"in_short": "Now add() works."},
    "a test name": {"in_short": "Now sums::small works."},
    "a file before a space": {"in_short": "The file sums.py works."},
    "a file in brackets": {"in_short": "Sums work (see notes.md)."},
    "a file in quotes": {"in_short": 'Sums work, says "notes.txt"!'},
} | {
    f"a file ending in {ending}": {"in_short": f"I read notes.{ending}, and it works."}
    for ending in ENDINGS
}


def tell(verdict, reason="Because", problems=(), **fields):
    """Give an answer with more fields than the three it had before this story."""
    action = say(verdict, reason, problems)
    action["say"][0]["answer"] |= fields
    return action


def write_take(number):
    """Write code that works, and differs from the other takes."""
    return write_calculator(f"# Take {number}.\n{ADD}")


def read_opened_story(factory):
    page = ShownPage(load_source(factory))
    return page.read_shown(find_entry_id(page, "Add numbers"))


def review_twice(story):
    """Let the reviewer ask, let the owner answer, and let the reviewer pass it."""
    first = tell("ask_owner", "Unclear", ["Say what it does"], in_short=FIRST)
    second = tell("passed", "Clear", in_short=SECOND)
    story.run(reviewing=[first, second])
    asked = f"Asked you on attempt 1. Reviewer: {FIRST}"
    assert read_line(story, "reviewing") == asked
    story.answer(approved=True, reason="Go ahead")
    run_until_idle(story.runner, story.config)


def test_every_agent_that_passed_a_step_speaks_for_itself(story):
    """An agent's sentence is lost, or stands behind the wrong name."""
    actions = {"test_writing": WRITE_TEST, "building": WRITE_CODE}
    script = {
        stage: [actions.get(stage, {}) | tell("passed", in_short=sentence)]
        for stage, sentence in SENTENCES.items()
    }
    story.run(**script)

    for stage, author in AGENTS.items():
        assert read_line(story, stage) == f"{author}: {SENTENCES[stage]}"


@pytest.mark.parametrize(
    ("stage", "verdict"),
    [*((stage, "ask_owner") for stage in AGENTS), ("building", "failed")],
)
def test_an_agent_that_asks_says_why_itself(story, stage, verdict):
    """A question from an agent only says that there is a question."""
    sentence = "I need to know which sums you want."
    story.run(**{stage: [tell(verdict, in_short=sentence)]})

    expected = f"Asked you on attempt 1. {AGENTS[stage]}: {sentence}"
    assert read_line(story, stage) == expected


def test_a_reviewer_that_sends_work_back_says_why_itself(story):
    """The factory speaks for a reviewer that found something to fix."""
    sentence = "The sum has no name that you would know."
    story.run(
        building=[WRITE_CODE, say("ask_owner")],
        reviewing=[tell("failed", in_short=sentence)],
    )

    expected = f"Sent back on attempt 1. Reviewer: {sentence}"
    assert read_line(story, "reviewing") == expected


def test_a_reviewer_still_speaks_when_no_fix_rounds_are_left(story):
    """The last review counts as the factory's decision, so its sentence is lost."""
    sentences = [f"Gap {number} is still there." for number in (1, 2, 3)]
    story.run(
        building=[write_take(number) for number in (1, 2, 3)],
        reviewing=[tell("failed", in_short=sentence) for sentence in sentences],
    )

    expected = f"Asked you on attempt 3. Reviewer: {sentences[-1]}"
    assert read_line(story, "reviewing") == expected


def test_the_lead_still_speaks_when_only_the_size_is_asked_about(story):
    """The question about size hides the lead's sentence, or the owner's answer."""
    object.__setattr__(story.config, "max_changed_lines", 5)
    sentence = SENTENCES["building"]
    story.run(building=[WRITE_CODE | tell("passed", in_short=sentence)])
    asked = f"Asked you on attempt 1. Lead: {sentence}"
    assert read_line(story, "building") == asked

    story.answer(approved=True)
    answered = f"Asked you on attempt 1. You approved. Lead: {sentence}"
    assert read_line(story, "building") == answered


@pytest.mark.parametrize(
    ("stage", "path", "text", "attempts"),
    [
        (
            "test_writing",
            "tests/acceptance/test_new.py",
            "def test_new():\n    assert True\n",
            2,
        ),
        ("building", "calculator.py", "def add(first, second):\n    return 0\n", 3),
    ],
    ids=["tests", "build"],
)
def test_work_that_was_not_accepted_does_not_speak_for_itself(
    story, stage, path, text, attempts
):
    """An agent says that all is well about work that the factory refused."""
    sentence = "All of it works."
    turns = [
        {"write": {path: f"# Take {number}.\n{text}"}}
        | tell("passed", in_short=sentence)
        for number in range(attempts)
    ]
    story.run(**{stage: turns})

    expected = f"Asked you on attempt {attempts}. Factory: {NONE_LEFT}"
    assert read_line(story, stage) == expected
    # The earlier attempts were refused too.
    assert sentence not in read_opened_story(story)


def test_a_run_that_was_rejected_does_not_speak_for_itself(story):
    """A reviewer that broke the rules still says that all is well."""
    sneaky = write_calculator("sneaky = 1\n")
    story.run(reviewing=[sneaky | tell("passed", in_short="All of it works.")])

    expected = f"Could not continue on attempt 1. Factory: {WENT_WRONG}"
    assert read_line(story, "reviewing") == expected
    assert "may not change" in story.last_verdict()["reason"]


@pytest.mark.parametrize("sentence", USABLE.values(), ids=USABLE)
def test_a_usable_sentence_is_shown(story, sentence):
    """A sentence at the edge of the rules is refused or cut off."""
    story.run(architecture_check=[tell("ask_owner", in_short=sentence)])

    expected = f"Asked you on attempt 1. Architect: {sentence.strip()}"
    assert read_line(story, "architecture_check") == expected


@pytest.mark.parametrize("fields", UNUSABLE.values(), ids=UNUSABLE)
def test_an_unusable_sentence_only_costs_the_sentence(story, fields):
    """Code is shown to the owner, or a bad sentence starts a new try."""
    story.run(architecture_check=[tell("ask_owner", "Which sums?", **fields)])

    expected = f"Asked you on attempt 1. Factory: {OTHER_QUESTION}"
    assert read_line(story, "architecture_check") == expected
    assert story.last_verdict()["reason"] == "Which sums?"
    assert [run["outcome"] for run in story.list_runs()] == ["succeeded"]


def test_another_unknown_field_is_still_refused(story):
    """Any answer is accepted now, so a misspelled field goes unnoticed."""
    odd = tell("passed", in_short="Sums fit.", mood="Happy")
    story.run(architecture_check=[odd, odd])

    expected = f"Could not continue on attempt 1. Factory: {WENT_WRONG}"
    assert read_line(story, "architecture_check") == expected
    assert [run["outcome"] for run in story.list_runs()] == ["failed", "failed"]


def test_an_opened_step_adds_only_the_sentences_of_earlier_attempts(story):
    """An earlier sentence or a recorded text is lost, or a sentence adds markup."""
    review_twice(story)
    passed = f"Passed on attempt 2. Reviewer: {SECOND}"
    assert read_line(story, "reviewing") == passed

    page = ShownPage(load_source(story))
    entry_id = find_entry_id(page, "Add numbers")
    step = find_step(page, entry_id, "reviewing")
    at_home = page.read_shown(within=step)
    time, cost = r"· \d+ s", "No cost recorded"
    first = rf"Attempt 1: Asked you {time} Unclear Say what it does "
    first += rf"You approved: Go ahead {cost}"
    second = rf"Attempt 2: Passed {time} Clear {cost}"
    assert re.fullmatch(rf"Review: done {first} {second}", at_home), at_home

    shown = page.read_shown(entry_id, within=step)
    before, *after = shown.split(f"Reviewer: {FIRST} ")
    assert len(after) == 1, f"The earlier sentence is there {len(after)} times"
    assert re.search(rf"Attempt 1: Asked you( {time})? $", before), before
    # Only the closed step shows the newest sentence.
    assert (before + after[0]).replace(f"{passed} ", "", 1) == at_home


def test_no_sentence_is_shown_while_no_story_is_opened(story):
    """The steps or the list of changes on home repeat a sentence."""
    review_twice(story)

    assert SECOND in read_opened_story(story)
    at_home = ShownPage(load_source(story)).read_shown()
    assert "reviewing passed: Clear" in at_home
    for words in (FIRST, SECOND, "Reviewer: ", "Factory: "):
        assert words not in at_home


def test_no_later_agent_gets_a_sentence(story):
    """An agent's kind words about its own work reach the reviewer or the lead."""
    object.__setattr__(story.config, "max_changed_lines", 5)
    story.run(
        architecture_check=[tell("passed", in_short="Sentence 1.")],
        test_writing=[WRITE_TEST | tell("passed", in_short="Sentence 2.")],
        building=[
            WRITE_CODE | tell("passed", in_short="Sentence 3."),
            write_take(2) | tell("passed", in_short="Sentence 4."),
        ],
        reviewing=[
            tell("failed", in_short="Sentence 5."),
            tell("passed", in_short="Sentence 6."),
        ],
    )
    assert read_line(story, "building").endswith("Lead: Sentence 3.")
    story.answer(approved=True)
    run_until_idle(story.runner, story.config)

    assert read_line(story, "reviewing").endswith("Reviewer: Sentence 6.")
    assert len(story.list_tasks("architecture_record")) == 1
    received = (story.folder / "tasks.jsonl").read_text()
    assert not re.findall(r"Sentence \d", received)


@pytest.mark.parametrize("sign", ["", "`"], ids=["usable", "unusable"])
def test_a_sentence_about_a_hidden_test_is_not_kept(epic, sign):  # noqa: F811
    """The sentence stops the hidden test, or gives an example away."""
    path = f"tests/examples/test_example_{epic.example_id}.py"
    sentence = f"I check that two and two make four{sign}."
    write = {"write": {path: GOOD_TEST}}
    shown = check(epic, write | tell("passed", in_short=sentence))

    assert "ready for you to confirm" in shown[0]
    assert read_example(epic)["test"] == GOOD_TEST
    kept = [*shown, load_source(epic)]
    for table in ("example_outcome", "run", "verdict", "job", "note", "tool_call"):
        kept.append(str(epic.read(f"select * from factory.{table}")))
    assert "two make four" not in " ".join(kept)


def test_agents_are_told_about_the_sentence(run_translator):  # noqa: F811
    """An agent isn't asked for a sentence, or the reviewer gets an older form."""
    answered = [claude_result(structured_output=VERDICT)]
    arguments = run_translator("claude", CLAUDE, answered).seen["arguments"]
    form = json.loads(arguments[arguments.index("--json-schema") + 1])
    assert set(form["required"]) == {"verdict", "reason", "problems", "in_short"}
    assert form["properties"]["in_short"]["description"] == DESCRIPTION

    reviewed = [opencode_text(json.dumps(VERDICT))]
    environment = run_translator("opencode", [], reviewed).seen["environment"]
    settings = json.loads(environment["OPENCODE_CONFIG_CONTENT"])
    prompt = settings["agent"]["factory"]["prompt"]
    # The form is the first JSON object in the prompt.
    reviewers_form, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("{") :])
    assert reviewers_form == form


def test_the_design_document_explains_the_sentence():
    """The document still says that every answer off the form is refused.

    It looks for the words "sentence", "missing" and "refuse" in the paragraphs or
    tables that name `in_short`.
    """
    document = Path(__file__).parents[2] / "docs" / "v1.md"
    paragraphs = document.read_text().split("\n\n")
    text = " ".join(part for part in paragraphs if "in_short" in part)
    for word in ("sentence", "missing", "refuse"):
        assert word in text, f"No {word!r} in what it says about in_short: {text!r}"
