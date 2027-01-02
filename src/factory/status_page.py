"""Writes the status page. It is made from the ledger, so nobody edits it."""

import os
import re
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any

import psycopg

from factory.claude_limit import describe_wait
from factory.config import FACTORY_PROJECT
from factory.factory_sentences import find_factory_sentence
from factory.interruptions import describe_interruptions, describe_missing_cost
from factory.plan_left import (
    count_percentage_left,
    describe_clock,
    describe_day,
    describe_pace,
    describe_stories_left,
)
from factory.since_change import describe_break, is_broken_since, split_at_last_change
from factory.size_answer import find_change
from factory.status import CHANGES_SHOWN, Rows, Status, read_status
from factory.step_names import STEP_NAMES
from factory.story_parts import STORY_PARTS, find_unusable_parts
from factory.trouble import find_troubles, list_broken_stages

STYLE = """
:root { color-scheme: light dark; --ground: light-dark(#f4f6f8, #12181f);
  --card: light-dark(#ffffff, #1b232c); --text: light-dark(#16202b, #e8edf2);
  --soft: light-dark(#4c5967, #a9b5c1); --line: light-dark(#d5dbe1, #34404c);
  --blue: light-dark(#1d4ed8, #8fb2ff); --box: light-dark(#e7ebef, #29333e);
  --green: light-dark(#17683a, #7ddc9c); --pale-green: light-dark(#dff5e6, #173a26);
  --yellow: light-dark(#4a3600, #ffd75e); --pale-yellow: light-dark(#ffe08a, #4a3a0b);
  --low: light-dark(#b98900, #ffd75e); }
body { font: 1rem/1.5 "IBM Plex Sans", system-ui, sans-serif; max-width: 560px;
  margin: 0 auto; padding: 1.5rem 1rem; background: var(--ground); color: var(--text);
  overflow-wrap: anywhere; }
h1 { font-size: 1.75rem; line-height: 1.25; margin: 0; }
h2 { font-size: 1.5rem; line-height: 1.25; margin: 0; padding: .75rem 0 .5rem;
  background: var(--ground); }
h2::before { content: ""; display: block; width: 40px; height: 4px;
  margin-bottom: .5rem; background: currentcolor; }
h3, h4, h5 { font-size: 1.125rem; line-height: 1.35; margin: 0 0 .35rem; }
a { color: var(--blue); }
.soft { color: var(--soft); font-size: .875rem; font-weight: 400; }
.label { background: var(--box); color: var(--text); font-size: .875rem;
  font-weight: 600; margin-right: .35rem; padding: .1rem .4rem; border-radius: 4px; }
h3 .label, h4 .label { display: block; width: fit-content; margin-bottom: .35rem; }
h2 + .soft { margin: 0 0 1rem; }
/* This space is inside the section, so its heading stays until the next one comes. */
section::after { content: ""; display: block; height: 2rem; }
/* On a lower screen the heading would take too much of the room. */
@media (min-height: 30rem) { h2 { position: sticky; top: 0; z-index: 1; } }
/* Keeps what a link leads to below a section heading of two lines. */
:target { scroll-margin-top: 7rem; }
.sentence { font-size: 1.25rem; margin: 1rem 0; }
.item + section, .sentence + section { margin-top: 2rem; }
.stories .urgent { color: var(--blue); }
.item { background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: .75rem 1rem; margin: .75rem 0; }
.result { font-size: 1.25rem; font-weight: 600; }
.mark { display: inline-block; border-radius: 6px; padding: 0 .6rem; font-weight: 700; }
.good { background: var(--pale-green); color: var(--green); }
.trouble { background: var(--pale-yellow); color: var(--yellow); }
.boxes { width: fit-content; margin: .75rem 0; }
.boxes > div { display: flex; justify-content: space-between; align-items: flex-end;
  gap: .375rem; }
.boxes .mark { display: flex; box-sizing: border-box; min-width: 44px;
  min-height: 44px; align-items: center; justify-content: center;
  text-decoration: none; }
/* Its words stand above the boxes beside it, so that the row stays narrow. */
.diamond { position: relative; padding-top: 1.5rem; line-height: 44px; }
.diamond .soft { position: absolute; top: 0; left: 0; line-height: 1.5rem;
  white-space: nowrap; }
.diamond:last-child .soft { left: auto; right: 0; }
.small-boxes { display: flex; flex-wrap: wrap; gap: .375rem; margin: .35rem 0; }
.small-boxes .mark { min-width: 1rem; padding: .1rem .4rem; text-align: center;
  text-decoration: none; }
/* Leaves room for the boxes above it, so that a tap hardly moves the page. */
.told { scroll-margin-top: 22rem; }
.health .path li { display: flex; justify-content: space-between; gap: 1rem;
  padding: .2rem 0; }
.plan h4, .health h4 { margin-top: 1rem; }
.left { display: flex; align-items: center; gap: .75rem; font-weight: 600; }
.battery { flex: 1; height: 1.25rem; padding: 2px; border: 2px solid var(--green);
  border-radius: 6px; }
.battery > div { height: 100%; border-radius: 2px; background: var(--green); }
.battery.low { border-color: var(--low); }
.battery.low > div { background: var(--low); }
h2:target { scroll-margin-top: 0; }
.urgent > .item { border-color: var(--blue); }
.item p { margin: .35rem 0; } dl { margin: .35rem 0; }
dt { color: var(--soft); font-size: .875rem; } dd { margin: 0 0 .35rem; }
code { font-family: ui-monospace, monospace; font-size: 1rem; background: var(--box);
  padding: .15rem .4rem; border-radius: 4px; user-select: all; }
.scroll { overflow-x: auto; }
/* Breaking inside words would squeeze the names in a table to a letter per line. */
table { border-collapse: collapse; width: 100%; overflow-wrap: normal; }
th, td { font-size: .875rem; text-align: right; padding: .3rem .6rem;
  border-bottom: 1px solid var(--line); white-space: nowrap;
  font-variant-numeric: tabular-nums; }
th:first-child, td:first-child { min-width: 130px; text-align: left;
  white-space: normal; }
ul, ol { padding-left: 1.2rem; margin: .5rem 0; }
.path { list-style: none; padding: 0; margin: .35rem 0; }
.path [aria-current] { font-weight: 600; }
.step, summary { margin-left: 1.2rem; padding: .2rem 0; }
:target .step, :target summary { box-sizing: border-box; min-height: 3.5rem;
  padding: 1rem 0; }
:target .path > li { border-top: 1px solid var(--line); }
summary { cursor: pointer; list-style-position: outside; }
.line { font-weight: 400; }
.attempt { background: var(--box); border-radius: 6px; font-weight: 400;
  margin: .5rem 0; padding: .75rem; white-space: pre-wrap; }
/* The long line starts at the goal's card. A short one leads to each effort. */
.efforts { margin: -.75rem 0 .75rem 12px; padding: .75rem 0 0 12px;
  border-left: 1px solid var(--line); }
.effort { position: relative; margin: 0 0 .75rem; }
.effort:last-child { margin-bottom: 0; }
.effort::before { content: ""; position: absolute; top: 1.5rem; left: -13px;
  width: 12px; border-top: 1px solid var(--line); }
/* The strip and the rows reach the edges of their card. */
.counts { background: var(--box); margin: .75rem -1rem 0; padding: .5rem 1rem; }
.stories { list-style: none; padding: 0; margin: 0 -1rem; }
.stories:last-child { margin-bottom: -.75rem; }
.stories > li { border-top: 1px solid var(--line); }
.total { border-top: 1px solid var(--line); margin: 0 -1rem; padding: .75rem 1rem 0; }
.total .soft + p { margin-top: .75rem; }
.row { display: block; box-sizing: border-box; min-height: 3.5rem;
  padding: .75rem 2.5rem .75rem 1rem; position: relative; color: inherit;
  text-decoration: none; }
.row::after { content: ""; position: absolute; top: 50%; right: 1.125rem;
  width: .5rem; height: .5rem; margin-top: -.3rem; border: solid var(--blue);
  border-width: 2px 2px 0 0; transform: rotate(45deg); }
.when-opened { display: none; }
:target .when-opened { display: block; }
/* The parts of a story only stand apart while it is opened. */
:target .part { margin-top: 2.25rem; }
.part h4 { font-size: 1.25rem; margin-bottom: .5rem; }
.part summary h4 { display: inline; }
.simple { background: var(--box); border-radius: 8px; padding: .75rem 1rem; }
.choice { border: 1px solid var(--line); border-radius: 8px; margin: .75rem 0;
  padding: .75rem 1rem 0; }
.item:target > h3 { font-size: 1.75rem; line-height: 1.25; }
/* A finished story is only shown while it is opened. This rule does without :has(), so
   that every browser can open one. */
.done > :not(:target), .done::after { display: none; }
/* A browser that doesn't know :has() skips these rules and shows the whole page. */
body:has(.item:target) > h1 { font-size: 1rem; }
body:has(.item:target) > :not(h1, section:has(:target)) { display: none; }
section:has(> .item:target) > :not(:target) { display: none; }
.health:has(.told:target) .told:not(:target) { display: none; }
.health:not(:has(.told:target)) .told:not(.shown-first) { display: none; }
"""

# A dot inside an amount or before a small letter, as in "e.g. this", ends nothing.
FIRST_SENTENCE = re.compile(r""".*?[.!?]["')\]]*(?=\s+[^\sa-z])""", re.DOTALL)

REFILLED = "Refilled since the last report. No new number yet."

# A reload would close what someone is reading. What is open in a hidden story has no
# rectangles on the screen, so it doesn't count.
SCRIPT = """
const hideOldNumbers = () => {
  for (const part of document.querySelectorAll("[data-refills-at]"))
    if (Date.now() >= part.dataset.refillsAt * 1000) part.textContent = "REFILLED";
};
addEventListener("DOMContentLoaded", hideOldNumbers);
setInterval(() => {
  hideOldNumbers();
  const opened = [...document.querySelectorAll("details[open]")];
  if (!opened.some((step) => step.getClientRects().length)) location.reload();
}, 30000);
""".replace("REFILLED", REFILLED)

# How many of the stories that finished last the card "Factory health" covers.
STORIES_IN_HEALTH = 5
GOOD_MARK = '<span class="mark good">✓</span>'
TROUBLE_MARK = '<span class="mark trouble">!</span>'
DIAMOND = '<span class="diamond"><span class="soft">last change</span> ◆</span>'
# How many changes to the factory the card lists, and how many stories from before.
FACTORY_CHANGES_SHOWN = 10
OLDER_STORIES_SHOWN = 10

# The parts of a story in the order the owner reads them, in the owner's words.
PART_LABELS = {
    "outcome": "What you get",
    "explanation": "In simple words",
    "why_now": "Why now",
    "worked_when": "You'll know it worked when",
    "unsure_about": "What the planner is unsure about",
    "choices": "Choices the planner made for you",
    "before": "Before",
    "after": "After",
    "demoable": "You can see the difference",
    "criteria": "Criteria",
}

CHOICE_LABELS = {
    "question": "Question",
    "pick": "The planner's pick",
    "pick_means": "What the pick means for you",
    "alternative": "The alternative",
    "alternative_means": "What the alternative means for you",
}

NOTHING_UNSURE = "Nothing the planner knows of"
NO_CHOICES = "No choices to make"

PLAN_NAMES = {"five_hour": "Next few hours", "seven_day": "This week"}
# A bar with less than this percentage left is yellow.
LOW_PERCENTAGE = 20
ABOUT_COPILOT = (
    "Copilot: the page can show what was charged, not how much of that plan is left."
)

# The order of the parts in an opened story. What the owner needs first comes first.
ORDER_UNDER_WAY = ("steps", "explanation", "change", "choices", "worked_when")
ORDER_AT_DEMO = ("worked_when", "question", "explanation", "steps", "choices")
ORDER_WHEN_FINISHED = (
    "explanation",
    "change",
    "steps",
    "choices",
    "worked_when",
    "pull_request",
)
ORDER_WHEN_STOPPED = (
    "question",
    "explanation",
    "change",
    "steps",
    "choices",
    "worked_when",
)

MEANING_OF_MERGED = "Merged means finished and part of your factory."
MEANING_OF_BUILT = (
    "Built means finished and in main, but not in the factory you use. That needs "
    "your final yes."
)
MEANING_OF_ENDED = (
    "Ended without merging means it stopped before it became part of your factory."
)
ABOUT_PULL_REQUEST = (
    "A pull request is the page on GitHub that shows everything that changed."
)
ABOUT_OLDER_STORIES = (
    "This story is older than the breakdown, so it has no simple words, choices or "
    "signs that it worked."
)
ABOUT_STORY_COST = (
    "The Claude plan amount is an estimate, not a bill. Copilot is charged. "
    "Planning is not included."
)

# What stands before an effort's total of each kind of cost, and what that cost means.
EFFORT_COST_LINES = {
    "subscription_usd": (
        "Claude plan: about",
        "You pay nothing extra for this. Your plan covers it. The amount is an "
        "estimate of what the work would cost without the plan.",
    ),
    "charged_usd": ("Copilot:", "This is charged, on top of your Claude plan."),
}
ABOUT_EFFORT_COST = (
    "This counts all work on the stories above, also on unfinished ones, and on this "
    "effort's hidden tests. Planning comes on top. It is recorded only for the whole "
    'workstream: see "Cost by workstream" at the bottom.'
)

BUILT = "built, waiting for your final yes"
WARNINGS_BEFORE_YES = (
    "These stories are in main, but not in the factory you use. Don't update it "
    "before your yes.",
    "If a story was taken out of main by hand, don't approve this card. Wait for the "
    "next one.",
)

CURRENT_STATES = {
    "queued": "queued",
    "claimed": "running",
    "waiting_on_owner": "waiting on you",
    "blocked": "blocked",
}

ENDINGS = {
    "passed": "Passed",
    "failed": "Sent back",
    "waiting_on_owner": "Asked you",
    "blocked": "Could not continue",
}

ANSWERS = {"passed": "You approved", "failed": "You declined"}
ASKED_FOR_CHANGE = "You asked for a change"

ABOUT_CHANGE = (
    "Keeps it as one story. The lead makes your change before the review. "
    "A note with an approval is only a remark."
)

KINDS_OF_COST = {
    "subscription_usd": "Claude plan (est.)",
    "charged_usd": "Copilot (charged)",
}

COST_COLUMNS = KINDS_OF_COST | {
    "merged": "Merged",
    "in_progress": "In progress",
    "planning": "Planning",
    "fix_rounds": "Fix rounds",
    "lost": "Failed or killed",
    "abandoned": "Abandoned",
}


def write_status_page(connection: psycopg.Connection, path: Path) -> None:
    page = render(read_status(connection), datetime.now().astimezone())
    path.parent.mkdir(parents=True, exist_ok=True)
    # Swapped in whole, so a browser never loads half a page.
    unfinished = path.with_suffix(f".{os.getpid()}.tmp")
    unfinished.write_text(page, encoding="utf-8")
    unfinished.replace(path)


def render(status: Status, now: datetime) -> str:
    _link_stories(status)
    waiting = [job for job in status.stopped_jobs if job["state"] != "blocked"]
    blocked = [job for job in status.stopped_jobs if job["state"] == "blocked"]
    question = status.final_question
    is_asking = question is not None and question["approved_at"] is None
    # The final yes waits only for these. Goals and efforts are neither finished nor
    # unfinished.
    unfinished = [
        entry
        for entry in status.approved_work
        if entry["finished"] is False and entry["project"] == FACTORY_PROJECT
    ]
    waiting_count = (
        len(waiting)
        + len(status.proposals)
        + len(status.examples_to_confirm)
        + (is_asking and not unfinished)
    )
    blocked_count = len(blocked) + len(status.drift)
    sections = [
        _summarize(status, waiting_count, blocked_count),
        _show_wait(status.wait, status.queued) if status.wait else "",
        _show_version_to_use(question) if question and not is_asking else "",
        _show_health(status.done, blocked_count, status.factory_changes)
        if status.done
        else "",
        _show_plan(status, now) if status.allowance_reports else "",
        _section(
            "What we are building and why",
            "Your goals, the efforts that work toward them, and all their stories. "
            "Tap a story to open it.",
            _show_work(status.approved_work),
        ),
        _section(
            "Waiting on you",
            "What needs your answer before it can go on.",
            ([_show_final_question(question, unfinished)] if is_asking else [])
            + [_show_job(job) for job in waiting]
            + [_show_proposal(proposal) for proposal in status.proposals]
            + [_show_example(example) for example in status.examples_to_confirm],
            is_urgent=True,
            heading_id="waiting",
        ),
        _section(
            "Blocked",
            "What is stuck or doesn't match git, and why.",
            [_show_job(job) for job in blocked]
            + [_show_drift(flag) for flag in status.drift],
            is_urgent=True,
            heading_id="blocked",
        ),
        _section(
            "Running",
            "What the factory is working on now, or will start next.",
            _show_running(status),
        ),
        _show_changes(status),
        _show_done(status.done),
        _show_examples(status.examples),
        _show_costs(
            "Cost by workstream",
            "What everything has cost so far.",
            status.workstream_costs,
        ),
        _show_costs(
            "Cost by story",
            "What each story has cost.",
            status.story_costs,
            _link_effort_costs(status.approved_work),
        ),
        _show_costs(
            "Cost by stage", "What each kind of work has cost.", status.stage_costs
        ),
    ]
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>({waiting_count}) Factory status</title><style>{STYLE}</style>"
        f"<script>{SCRIPT}</script></head>"
        f"<body><h1>Factory status</h1>"
        f'<div class="soft">Written {show_time(now)}</div>'
        f"{''.join(sections)}</body></html>\n"
    )


def _link_stories(status: Status) -> None:
    """Give each story on the map one entry to open, and that entry what it adds."""
    listed = status.stopped_jobs + status.running + status.queued + status.done
    entries: dict[int, dict[str, Any]] = {}
    # Only a queued story with a mismatch has no other entry, so mismatches come last.
    for entry in listed + status.drift:
        entries.setdefault(entry["story_id"], entry)
    work = status.approved_work
    efforts = {entry["id"]: entry["name"] for entry in work if entry["kind"] == "epic"}
    for story in [entry for entry in work if entry["kind"] == "story"]:
        opened = entries[story["id"]]
        opened["approved"] = story
        opened["effort"] = efforts.get(story["parent_id"])
        opened["other_mismatches"] = [
            flag["detail"]
            for flag in status.drift
            if flag["story_id"] == story["id"] and flag is not opened
        ]


def _show_top(entry: dict[str, Any], has_question: bool) -> str:
    """Show what stands above the parts of an opened story."""
    story, effort = entry["approved"], entry["effort"]
    shown_effort = f"Effort: {escape(effort)}" if effort else "No effort"
    if story["awaits_final_yes"]:
        meaning = MEANING_OF_BUILT
    else:
        meaning = MEANING_OF_MERGED if story["merged"] else MEANING_OF_ENDED
    return (
        '<div class="when-opened">'
        f'<p><a href="#map-{story["id"]}">Back to the map</a></p>'
        f"<p><b>{escape(_find_outcome(story['body']))}</b></p>"
        f'<p class="soft">{shown_effort}</p>'
        f"{f'<p>{meaning}</p>' if story['finished'] else ''}"
        f"{'' if has_question else _show_other_mismatches(entry)}</div>"
    )


def _show_other_mismatches(entry: dict[str, Any]) -> str:
    """Show the mismatches that home lists as entries of their own."""
    return "".join(
        f'<p class="when-opened">Doesn\'t match git: {escape(mismatch)}</p>'
        for mismatch in entry.get("other_mismatches", [])
    )


def _show_health(done: Rows, blocked: int, changes: Rows) -> str:
    """Show whether the last stories ran well, also since the factory's last change.

    The finished stories and the changes come newest first.
    """
    stories = done[:STORIES_IN_HEALTH][::-1]
    troubled = [story for story in stories if find_troubles(story)]
    since, before = split_at_last_change(changes, done)
    quiet = len(stories) - len(troubled)
    summary = [f"{quiet} of your last {_count_noun(len(stories))} ran without trouble."]
    if changes:
        summary.append(_count_since_change(len(since)))
    if is_broken_since(since, before):
        result = f"{TROUBLE_MARK} Broken since your last change"
        summary = describe_break(since, before)
    elif len(troubled) <= 1 and not blocked:
        result = f"{GOOD_MARK} Healthy"
    else:
        result = f"{TROUBLE_MARK} Needs a look"
    things = _count_things(blocked)
    link = f'<p><a href="#blocked">{things} blocked now.</a></p>' if blocked else ""
    told = "".join(
        _show_told(story, stories[number:], is_first=story in troubled[-1:])
        for number, story in enumerate(stories, 1)
    )
    return (
        '<div class="item health"><h3>Factory health</h3>'
        f'<p class="result">{result}</p>'
        f"{''.join(map(_show_line, summary))}{link}"
        f"{_show_boxes(stories, since if changes else None)}{told}"
        f"{_show_factory_changes(changes, done) if changes else ''}"
        f"{_show_broken_steps(stories)}</div>"
    )


def _count_since_change(stories: int) -> str:
    if not stories:
        return "None has run since your last change."
    verb = "has" if stories == 1 else "have"
    return f"{_count_noun(stories)} {verb} run since your last change."


def _count_noun(stories: int) -> str:
    return f"{stories} {'story' if stories == 1 else 'stories'}"


def _count_things(things: int) -> str:
    return "1 thing is" if things == 1 else f"{things} things are"


def _show_boxes(stories: Rows, since: Rows | None) -> str:
    """Show a box for each story, as a link to what happened to it.

    A diamond stands before the first one that began since the factory's last change.
    Without a recorded change, since is None and there is no diamond.
    """
    boxes = [_show_box(story, "health") for story in stories]
    if since is not None:
        began_since = [story in since for story in stories]
        boxes.insert((*began_since, True).index(True), DIAMOND)
    ages = '<div class="soft"><span>older</span> <span>newest</span></div>'
    return (
        f'<div class="boxes"><div>{"".join(boxes)}</div>'
        f"{ages if len(stories) > 1 else ''}</div>"
    )


def _show_box(story: dict[str, Any], target: str) -> str:
    """Show the mark of a story, as a link to its entry of this kind."""
    mark, kind, words = (
        ("!", "trouble", "trouble")
        if find_troubles(story)
        else ("✓", "good", "no trouble")
    )
    return (
        f'<a class="mark {kind}" href="#{target}-{story["story_id"]}" '
        f'aria-label="{escape(story["name"])}: {words}">{mark}</a>'
    )


def _show_factory_changes(changes: Rows, done: Rows) -> str:
    """Show how the stories went after each change to the factory, closed at first."""
    shown = ""
    for change in changes[:FACTORY_CHANGES_SHOWN]:
        # Without the changes after it, this one is the last.
        stories, done = split_at_last_change([change], done)
        shown += (
            f"<h4>◆ {escape(change['name'] or 'A change without a name')}</h4>"
            f'<p class="soft">since {show_time(change["recorded_at"])}</p>'
            f"{_show_stories_after(stories)}"
        )
    _, older = split_at_last_change(changes[-1:], done)
    if older:
        shown += "<h4>Before changes were recorded</h4>"
        shown += _show_stories_after(older[:OLDER_STORIES_SHOWN])
    if len(older) > OLDER_STORIES_SHOWN:
        shown += f'<p class="soft">Only the newest {OLDER_STORIES_SHOWN} are shown.</p>'
    return (
        "<details><summary>How it went after each change</summary>"
        "<p>After a change doesn't always mean because of it.</p>"
        f"{shown}</details>"
    )


def _show_stories_after(stories: Rows) -> str:
    """Show a small box for each story, then what went wrong, the oldest first."""
    if not stories:
        return "<p>No story has finished.</p>"
    boxes, lines = "", ""
    for story in reversed(stories):
        boxes += _show_box(story, "story")
        if troubles := find_troubles(story):
            # The same thing can go wrong more than once.
            reasons = " ".join(dict.fromkeys(sentence for _, sentence in troubles))
            lines += (
                f"<p><b>{escape(story['name'])}.</b> {_name_broken_steps(story)} "
                f"{escape(reasons)}</p>"
            )
    return f'<div class="small-boxes">{boxes}</div>{lines}'


def _name_broken_steps(story: dict[str, Any]) -> str:
    steps = ", ".join(STEP_NAMES[stage] for stage in list_broken_stages(story))
    return f"Broke at: {steps}."


def _show_told(story: dict[str, Any], later: Rows, is_first: bool) -> str:
    """Tell what happened to a story, and how the later ones went."""
    troubles = find_troubles(story)
    lines, link = ["It ran without trouble."], ""
    if troubles:
        lines = [
            _name_broken_steps(story),
            *(sentence for _, sentence in troubles),
            f"Extra cost: {_describe_extra_cost(story)}",
            _describe_since(later),
        ]
        link = f'<p><a href="#story-{story["story_id"]}">Open this story</a></p>'
    return (
        f'<div class="told{" shown-first" if is_first else ""}" '
        f'id="health-{story["story_id"]}"><p><b>{escape(story["name"])}</b></p>'
        f"{''.join(map(_show_line, lines))}{link}</div>"
    )


def _describe_extra_cost(story: dict[str, Any]) -> str:
    """Give both kinds of cost of the runs that trouble led to, never added up."""
    charge, estimate = story["extra_charged_usd"], story["extra_subscription_usd"]
    is_missing = story["extra_runs_without_cost"] > 0
    amounts = []
    if charge is not None:
        amounts.append(f"{_show_dollars(charge)} on Copilot.")
    if estimate is not None:
        about = "About" if amounts else "about"
        amounts.append(
            f"{about} {_show_dollars(estimate)} of your Claude plan (estimate)."
        )
    if not amounts:
        return "not recorded." if is_missing else "none."
    if is_missing:
        amounts.append("The real amount is higher.")
    return " ".join(amounts)


def _describe_since(later: Rows) -> str:
    """Say how the stories went that finished after one with trouble."""
    if not later:
        return "No story has finished since then."
    count = len(later)
    quiet = sum(not find_troubles(story) for story in later)
    everyone = "the one story after it" if count == 1 else f"all {count} stories"
    if quiet == 0:
        return f"Since then: {everyone} had trouble."
    who = everyone if quiet == count else f"{quiet} of {count} stories"
    return f"Since then: {who} ran without trouble."


def _show_broken_steps(stories: Rows) -> str:
    """Show at which steps these stories had trouble, closed at first."""
    rows = ""
    for stage, name in STEP_NAMES.items():
        count = sum(stage in list_broken_stages(story) for story in stories)
        shown = f"{TROUBLE_MARK} {_count_noun(count)}" if count else "no trouble"
        rows += f"<li><span>{name}</span> <span>{shown}</span></li>"
    return (
        "<details><summary>Which part breaks</summary>"
        f'<ol class="path">{rows}</ol></details>'
    )


def _summarize(status: Status, waiting: int, blocked: int) -> str:
    """Say what runs and what needs the owner, with links to what does."""
    running, queued = len(status.running), len(status.queued)
    parts = [f"{_count_active(running)} running." if running else "Nothing is running."]
    if queued:
        parts.append(f"{_count_active(queued)} queued.")
    if waiting:
        questions = "1 question waits" if waiting == 1 else f"{waiting} questions wait"
        parts.append(f'<a href="#waiting">{questions} for you.</a>')
    else:
        parts.append("Nothing waits for you.")
    if blocked:
        parts.append(f'<a href="#blocked">{_count_things(blocked)} blocked.</a>')
    return f'<p class="sentence">{" ".join(parts)}</p>'


def _count_active(stories: int) -> str:
    return f"{_count_noun(stories)} {'is' if stories == 1 else 'are'}"


def _show_wait(wait: dict[str, Any], queued: Rows) -> str:
    """Say why nothing happens during a Claude limit, and when it goes on."""
    moment = show_time(wait["next_try_at"])
    if wait["resets_at"]:
        line, then = f"It resets {moment}.", "Then the work goes on by itself."
    else:
        line, then = "Claude gave no reset time.", f"The next try is after {moment}."
    if not queued:
        then = "No story is queued, so nothing starts by itself."
    elif not _can_any_start(queued):
        then = "No queued story can start, so nothing starts by itself."
    return (
        f'<div class="item"><b>{describe_wait(wait)}</b><div>{line} {then}</div></div>'
    )


def _show_version_to_use(question: dict[str, Any]) -> str:
    """Say what to update to after the final yes, until the next merge."""
    if not question["is_newest_merge"]:
        return ""
    merged = sum(story["merged"] for story in question["stories"])
    return _show_line(
        f"You said yes to {_count_noun(merged)}. Update your factory to version "
        f"{_shorten(question['version'])}, and to nothing newer."
    )


def _show_final_question(question: dict[str, Any], unfinished: Rows) -> str:
    """Show the card of a finished row, which can't be answered during other work."""
    stories = "".join(
        f"<li>{_link_name(story)}{_show_signs(story['worked_when'])}</li>"
        if story["merged"]
        else f"<li>{escape(story['name'])}: ended, not in this version</li>"
        for story in question["stories"]
    )
    others = ", ".join(question["other_stories"])
    return _item(
        "Try these stories together",
        f"since {show_time(question['asked_at'])}",
        f"<ol>{stories}</ol>"
        f"{_show_line(f'Also in this version: {others}' if others else '')}"
        f"{''.join(map(_show_line, WARNINGS_BEFORE_YES))}"
        f"<p>Version to try: <code>{_shorten(question['version'])}</code></p>"
        f"{_show_answers(question, unfinished)}",
    )


def _show_answers(question: dict[str, Any], unfinished: Rows) -> str:
    """Show how to answer the card, or what it waits for, and the last "not yet"."""
    said = renewal = ""
    if question["not_yet_note"] is not None:
        said = f'Not yet. Your note: "{question["not_yet_note"]}"'
        renewal = "This card gets a new number after the next story is merged."
        if not unfinished:
            renewal += " You can still say yes to this version."
    if unfinished:
        names = ", ".join(map(_link_name, unfinished))
        wait = f"<p>This card waits for: {names}. You can answer after that.</p>"
        return f"{_show_line(said)}{wait}{_show_line(renewal)}"
    item = f"r{question['id']}"
    return (
        f"<p>Yes: <code>factory approve {item}</code></p>"
        f'<p>Not yet: <code>factory decline {item} "what is wrong"</code></p>'
        '<p>"Not yet" keeps your note. No story ends, and nothing leaves main.</p>'
        f"{_show_line(said)}{_show_line(renewal)}"
    )


def _link_name(story: dict[str, Any]) -> str:
    """Show the name of a story as a link to its entry."""
    return f'<a href="#story-{story["id"]}">{escape(story["name"])}</a>'


def _show_signs(worked_when: Any) -> str:
    """Show what to check for a story. Stories from before may have no such list."""
    is_usable = STORY_PARTS["worked_when"].is_usable(worked_when)
    return _show_list(worked_when) if is_usable else ""


def _shorten(version: str) -> str:
    return version[:10]


def _can_any_start(queued: Rows) -> bool:
    return any(job["can_start"] for job in queued)


def _show_plan(status: Status, now: datetime) -> str:
    """Show what was left of the Claude plan when Claude last reported it."""
    report = status.allowance_reports[-1]
    parts = "".join(
        f"<h4>{name}</h4>{_show_plan_part(kind, status, now)}"
        for kind, name in PLAN_NAMES.items()
        if report[f"{kind}_used"] is not None
    )
    reported_at = report["reported_at"].astimezone()
    day, clock = reported_at.strftime("%a %b %-d"), describe_clock(reported_at)
    return (
        f'<div class="item plan"><h3>Claude plan left</h3>{parts}'
        f'<p class="soft">Reported {day} at {clock}.</p>'
        f'<p class="soft">{ABOUT_COPILOT}</p></div>'
    )


def _show_plan_part(kind: str, status: Status, now: datetime) -> str:
    """Show how much is left until the next refill, and if that is enough."""
    report = status.allowance_reports[-1]
    refill = report[f"{kind}_resets_at"]
    if refill <= now:
        return f"<div>{REFILLED}</div>"
    left = count_percentage_left(report[f"{kind}_used"])
    lines = [f"Refills {describe_day(refill, now)} at {describe_clock(refill)}."]
    if left:
        lines.append(describe_pace(kind, report, now))
    if left and kind == "seven_day":
        lines.append(describe_stories_left(status.allowance_reports, status.done, left))
    # The page's script replaces all of this once the refill time has passed.
    return (
        f'<div data-refills-at="{refill.timestamp()}"><div class="left">'
        f'<div class="battery{" low" if left < LOW_PERCENTAGE else ""}">'
        f'<div style="width: {left}%"></div></div>'
        f"<div>{f'{left}% left' if left else 'Used up'}</div></div>"
        f"{''.join(map(_show_line, lines))}</div>"
    )


def _section(
    title: str,
    line: str,
    items: list[str],
    is_urgent: bool = False,
    heading_id: str = "",
) -> str:
    """Show a section of the page. The line explains what is in it."""
    content = "".join(items) or '<p class="soft">Nothing.</p>'
    shown_id = f' id="{heading_id}"' if heading_id else ""
    return (
        f'<section class="{"urgent" if is_urgent else ""}"><h2{shown_id}>{title}</h2>'
        f'<p class="soft">{line}</p>{content}</section>'
    )


def _show_work(work: Rows) -> list[str]:
    """Show each goal with its efforts and their stories, then what has no parent."""
    goals, efforts, stories = (
        [entry for entry in work if entry["kind"] == kind]
        for kind in ("goal", "epic", "story")
    )
    groups = [_show_goal(goal, _list_parts(goal, efforts), stories) for goal in goals]
    loose_efforts = _list_loose(efforts, goals)
    if loose_efforts:
        shown = _show_efforts(loose_efforts, stories)
        groups.append(_show_group("Efforts without a goal", "") + shown)
    loose_stories = _list_loose(stories, efforts)
    if loose_stories:
        shown = _show_stories(loose_stories)
        groups.append(_show_group("Stories without an effort", shown))
    return groups


def _list_parts(parent: dict[str, Any], entries: Rows) -> Rows:
    return [entry for entry in entries if entry["parent_id"] == parent["id"]]


def _list_loose(entries: Rows, parents: Rows) -> Rows:
    # An entry can also be part of something else, such as a workstream.
    parent_ids = {parent["id"] for parent in parents}
    return [entry for entry in entries if entry["parent_id"] not in parent_ids]


def _show_group(title: str, content: str, label: str = "") -> str:
    """Show the card of a group of work. The content is markup, the title is not."""
    heading = f"<h3>{_show_label(label)}{escape(title)}</h3>"
    return f'<div class="item">{heading}{content}</div>'


def _show_label(label: str) -> str:
    """Say what kind of thing the name or state after it belongs to."""
    return f'<span class="label">{escape(label)}</span> ' if label else ""


def _add_project(words: str, entry: dict[str, Any]) -> str:
    """Name the entry's project after these words, if there are several projects."""
    project = entry["project_to_name"]
    return f"{words} in {project}" if project else words


def _show_goal(goal: dict[str, Any], efforts: Rows, stories: Rows) -> str:
    missing = "" if efforts else '<p class="soft">No efforts yet</p>'
    content = _show_text(goal["body"]) + missing
    card = _show_group(goal["name"], content, _add_project("Goal", goal))
    return card + _show_efforts(efforts, stories)


def _show_text(body: dict[str, Any]) -> str:
    return "".join(f"<div>{_show_value(value)}</div>" for value in body.values())


def _show_efforts(efforts: Rows, stories: Rows) -> str:
    shown = "".join(
        _show_effort(effort, _list_parts(effort, stories)) for effort in efforts
    )
    return f'<div class="efforts">{shown}</div>' if shown else ""


def _show_effort(effort: dict[str, Any], stories: Rows) -> str:
    missing = '<div class="soft">No stories yet</div>'
    return (
        '<div class="item effort">'
        f"<h4>{_show_label(_add_project('Effort', effort))}"
        f"{escape(effort['name'])}</h4>{_show_text(effort['body'])}"
        f"{_count_stories(stories) if stories else missing}"
        f"{_show_stories(stories)}"
        f"{_show_effort_cost(effort, stories) if stories else ''}</div>"
    )


def _show_effort_cost(effort: dict[str, Any], stories: Rows) -> str:
    """Show both kinds of cost of an effort's stories and hidden tests."""
    # The runs that write hidden tests are recorded on the effort itself.
    spenders = [effort, *stories]
    lines = ""
    for name, (words, meaning) in EFFORT_COST_LINES.items():
        amounts = [entry[name] for entry in spenders if entry[name] is not None]
        if amounts:
            lines += (
                f"<p><b>{words} {_show_dollars(sum(amounts))}</b></p>"
                f'<p class="soft">{meaning}</p>'
            )
    if lines:
        lines += f'<p class="soft">{ABOUT_EFFORT_COST}</p>'
    else:
        lines = "<p>No cost recorded</p>"
    missing = sum(entry["runs_without_cost"] for entry in spenders)
    if missing:
        lines += (
            '<p class="soft">Times an agent finished without a recorded cost: '
            f"{missing}. The real amounts may be higher.</p>"
        )
    # Not an .item, because a link to an .item hides the rest of the page.
    return (
        f'<div class="total" id="cost-{effort["id"]}">'
        f"<h5>What this effort has cost so far</h5>{lines}</div>"
    )


def _link_effort_costs(work: Rows) -> str:
    """Link to the total of each effort that has one."""
    parent_ids = {entry["parent_id"] for entry in work if entry["kind"] == "story"}
    links = ", ".join(
        f'<a href="#cost-{entry["id"]}">{escape(entry["name"])}</a>'
        for entry in work
        if entry["kind"] == "epic" and entry["id"] in parent_ids
    )
    if not links:
        return ""
    return (
        '<p class="soft">The total of an effort stands below its stories on the map: '
        f"{links}</p>"
    )


def _count_stories(stories: Rows) -> str:
    endings = [_name_ending(story) for story in stories if story["finished"]]
    merged, built = endings.count("merged"), endings.count(BUILT)
    ended = len(endings) - merged - built
    counts = [f"{merged} merged", f"{len(stories) - len(endings)} under way"]
    if ended:
        counts.append(f"{ended} ended without merging")
    if built:
        counts.append(f"{built} {BUILT}")
    return (
        '<div class="soft counts">'
        f"<div>{_count_noun(len(stories))} in this effort</div>"
        f"<div>{', '.join(counts)}. "
        f"{MEANING_OF_MERGED}</div></div>"
    )


def _show_stories(stories: Rows) -> str:
    rows = "".join(
        f'<li id="map-{story["id"]}">{_show_row(story)}</li>' for story in stories
    )
    return f'<ul class="stories">{rows}</ul>' if rows else ""


def _show_row(story: dict[str, Any]) -> str:
    """Show a story on the map, as a link to its entry."""
    is_urgent = story["state"] in ("waiting_on_owner", "blocked")
    content = (
        f'<div class="soft">{_show_label(_add_project("Story", story))}'
        f'<span class="{"urgent" if is_urgent else ""}">{_describe_state(story)}</span>'
        f"</div><div><b>{escape(_find_outcome(story['body']))}</b></div>"
        f'<div class="soft">{escape(story["name"])}</div>'
    )
    return f'<a class="row" href="#story-{story["id"]}">{content}</a>'


def _describe_state(story: dict[str, Any]) -> str:
    # The ledger says merged before the last step is done, so finished comes first.
    if story["finished"]:
        return _name_ending(story)
    number = list(STEP_NAMES).index(story["stage"]) + 1
    return (
        f"Step {number} of {len(STEP_NAMES)}: {STEP_NAMES[story['stage']]}, "
        f"{CURRENT_STATES[story['state']]}"
    )


def _find_outcome(body: dict[str, Any]) -> str:
    """Return what the owner gets. Stories from before have no line for it."""
    if body.get("outcome"):
        return str(body["outcome"])
    first_sentence = FIRST_SENTENCE.match(body["after"])
    return first_sentence[0] if first_sentence else body["after"]


def _show_job(job: dict[str, Any]) -> str:
    evidence = job["evidence"]
    problems = [problem[:600] for problem in evidence.get("problems", [])]
    is_at_demo = job["stage"] == "demo" and job["state"] == "waiting_on_owner"
    item = f"j{job['job_id']}"
    return _show_entry(
        job,
        f"since {show_time(job['recorded_at'])}",
        ORDER_AT_DEMO if is_at_demo else ORDER_WHEN_STOPPED,
        question=f"<p>{escape(job['reason'][:1500])}</p>"
        + _show_list(problems)
        + _show_other_mismatches(job)
        + (_show_demo_change(job) if is_at_demo else "")
        + _show_link(evidence.get("pull_request"))
        + _show_commands(item, _describe_declining(job))
        + (_show_change_command(item) if "asked_about_size" in evidence else ""),
    )


def _describe_declining(job: dict[str, Any]) -> str:
    if job["stage_if_declined"]:
        return "Declining sends it back to the lead."
    ending, place = "Declining ends the story.", job["place"]
    if not place or place["position"] == place["total"] or job["merged"]:
        return ending
    return f"{ending} The next story in the row then starts without it."


def _show_demo_change(job: dict[str, Any]) -> str:
    """Show before and after, on home only if the demo step recorded them."""
    if "before" in job["evidence"]:
        return _show_change(job["evidence"])
    body = job["approved"]["body"]
    return f'<div class="when-opened">{_show_change(body)}</div>'


def _show_change(source: dict[str, Any]) -> str:
    return _show_fields({"before": source["before"], "after": source["after"]})


def _show_list(texts: list[str]) -> str:
    rows = "".join(f"<li>{escape(text)}</li>" for text in texts)
    return f"<ul>{rows}</ul>" if rows else ""


def _show_proposal(proposal: dict[str, Any]) -> str:
    replaced = proposal["replaced_body"]
    body = _show_body(proposal["body"])
    reason = f"<p>{escape(proposal['reason'])}</p>"
    # A story that explains itself opens with what the owner gets.
    is_explained = _explains_itself(proposal["body"])
    kind = _add_project(proposal["kind"], proposal)
    return _item(
        f"{'Change' if replaced else 'New'} {kind}: {proposal['name']}",
        f"from {proposal['author']}, {show_time(proposal['proposed_at'])}",
        (body + reason if is_explained else reason + body)
        + (f"<p>It replaces:</p>{_show_body(replaced)}" if replaced else "")
        + _show_commands(f"p{proposal['id']}"),
    )


def _explains_itself(body: dict[str, Any]) -> bool:
    # Goals, efforts and stories from before don't have the parts for it.
    return not find_unusable_parts(body)


def _show_body(body: dict[str, Any]) -> str:
    return _show_fields(_label_parts(body) if _explains_itself(body) else body)


def _label_parts(body: dict[str, Any]) -> dict[str, Any]:
    """Put a story's parts in reading order, under labels in plain words."""
    choices = [
        {label: choice[name] for name, label in CHOICE_LABELS.items()}
        for choice in body["choices"]
    ]
    return _label_fields(body | {"choices": choices or NO_CHOICES})


def _label_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Put those fields of a story that are there in order, and label them."""
    shown = dict(fields)
    if shown.get("unsure_about") == []:
        shown["unsure_about"] = NOTHING_UNSURE
    labeled = {
        label: shown[name] for name, label in PART_LABELS.items() if name in shown
    }
    # A field the planner added is still something the owner approves.
    others = {name: shown[name] for name in shown if name not in PART_LABELS}
    return labeled | others


def _show_example(example: dict[str, Any]) -> str:
    item = f"e{example['id']}"
    return _item(
        "Confirm a hidden test",
        f"for {example['epic']}",
        f"<p>Read it with <code>factory show {item}</code></p>" + _show_commands(item),
    )


def _show_repo_problem(flag: dict[str, Any]) -> str:
    """Show why a project's repo can't be used, and how the factory goes on."""
    if flag["next_try_at"]:
        way_on = f"The next try is after {show_time(flag['next_try_at'])}."
    else:
        way_on = "When this is solved, start it with: <code>factory run</code>"
    return _item(
        "Repo",
        f"can't be used yet, found {show_time(flag['found_at'])}",
        f"<p>{escape(flag['detail'])}</p><p>{way_on}</p>",
    )


def _show_drift(flag: dict[str, Any]) -> str:
    if flag["is_about_repo"]:
        return _show_repo_problem(flag)
    note = f"doesn't match git, found {show_time(flag['found_at'])}"
    detail = f"<p>{escape(flag['detail'])}</p>"
    # A branch that belongs to no story has no path.
    if not flag["name"]:
        project = flag["project_to_name"]
        return _item("Git", f"{note}, in {project}" if project else note, detail)
    question = detail + _show_other_mismatches(flag)
    return _show_entry(flag, note, ORDER_WHEN_STOPPED, question=question)


def _show_path(story: dict[str, Any]) -> str:
    """Show the steps of a story, given its stage, state, fix round and attempts."""
    steps = "".join(
        f"<li{' aria-current="step"' if state.startswith('current') else ''}>"
        + _show_step(
            f'{STEP_NAMES[stage]}: <span class="soft">{state}</span>',
            [attempt for attempt in story["attempts"] if attempt["stage"] == stage],
            is_done=state == "done",
        )
        + "</li>"
        for stage, state in zip(STEP_NAMES, _list_step_states(story), strict=True)
    )
    return f'<ol class="path">{steps}</ol>'


def _show_step(title: str, attempts: Rows, is_done: bool) -> str:
    """Show a step, which can be opened if it has attempts. The title is markup."""
    if not attempts:
        return f'<div class="step">{title}</div>'
    newest = len(attempts)
    shown = "".join(
        _show_attempt(number, attempt, is_newest=number == newest)
        for number, attempt in enumerate(attempts, 1)
    )
    line = escape(_describe_newest_attempt(attempts, is_done))
    return (
        f'<details><summary class="step">{title} '
        f'<span class="when-opened line">{line}</span>'
        f"{_count_notes(attempts)}</summary>{shown}</details>"
    )


def _count_notes(attempts: Rows) -> str:
    """Say how many notes all attempts at a step have, if there are any."""
    count = sum(len(attempt["notes"]) for attempt in attempts)
    if not count:
        return ""
    noun = "note" if count == 1 else "notes"
    return f' <span class="when-opened soft">{count} {noun} inside</span>'


def _describe_newest_attempt(attempts: Rows, is_done: bool) -> str:
    """Say in one line how the newest attempt at a step ended."""
    newest, number = attempts[-1], len(attempts)
    sentence = (
        _quote_agent(newest)
        if newest["in_short"]
        else f"Factory: {find_factory_sentence(newest)}"
    )
    if is_done and number == 1 and newest["result"] == "passed":
        return sentence
    answer = f" {_read_answer(newest)[0]}." if newest["answer"] else ""
    return f"{ENDINGS[newest['result']]} on attempt {number}.{answer} {sentence}"


def _quote_agent(attempt: dict[str, Any]) -> str:
    return f"{_tidy(attempt['agent'])}: {attempt['in_short']}"


def _show_attempt(number: int, attempt: dict[str, Any], is_newest: bool) -> str:
    facts = [f"fix round {attempt['fix_round']}"] if attempt["fix_round"] else []
    facts.append(_show_duration(attempt["duration"]))
    # The closed step already shows the sentence of the newest attempt.
    sentence = (
        f'<p class="when-opened">{escape(_quote_agent(attempt))}</p>'
        if attempt["in_short"] and not is_newest
        else ""
    )
    return (
        f'<div class="attempt"><b>Attempt {number}: {ENDINGS[attempt["result"]]}</b> '
        f'<span class="soft">· {" · ".join(facts)}</span>{sentence}'
        f"<p>{escape(attempt['reason'])}</p>"
        f"{_show_line(describe_interruptions(attempt))}"
        f"{_show_list(attempt['problems'])}{_show_explanation(attempt)}"
        f"{_show_notes(attempt)}{_show_answer(attempt)}"
        f'<div class="soft">{_show_spent(attempt)}'
        f"{_show_line(describe_missing_cost(attempt))}</div></div>"
    )


def _show_line(text: str) -> str:
    return f"<p>{escape(text)}</p>" if text else ""


def _show_explanation(attempt: dict[str, Any]) -> str:
    if not attempt["explanation"]:
        return ""
    author = _tidy(attempt["agent"]).lower()
    return f"<p><b>The {author}'s explanation:</b> {escape(attempt['explanation'])}</p>"


def _show_notes(attempt: dict[str, Any]) -> str:
    if not attempt["notes"]:
        return ""
    author = _tidy(attempt["agent"]).lower()
    return f"<p><b>What the {author} also noted, for you to read:</b></p>" + _show_list(
        attempt["notes"]
    )


def _show_spent(spender: dict[str, Any]) -> str:
    """Show both kinds of cost of an attempt or a story, never added up."""
    costs = [
        f"{label} {_show_dollars(spender[name])}"
        for name, label in KINDS_OF_COST.items()
        if spender[name] is not None
    ]
    return " · ".join(costs) or "No cost recorded"


def _show_answer(attempt: dict[str, Any]) -> str:
    if not attempt["answer"]:
        return ""
    answer, words = _read_answer(attempt)
    return f"<p><b>{answer}:</b> {escape(words)}</p>"


def _read_answer(attempt: dict[str, Any]) -> tuple[str, str]:
    """Return what the owner decided about an attempt, and their words."""
    answer, reason = attempt["answer"], attempt["answer_reason"]
    change = find_change(answer, reason) if attempt["asked_about_size"] else None
    if change is not None:
        return ASKED_FOR_CHANGE, change
    return ANSWERS[answer], reason


def _list_step_states(story: dict[str, Any]) -> list[str]:
    # A story's newest job only stays passed when no step follows it.
    if story["state"] == "passed":
        return ["done"] * len(STEP_NAMES)
    if story["state"] == "failed":
        here, later = "stopped", "not reached"
    else:
        here, later = f"current, {CURRENT_STATES[story['state']]}", "still to come"
        if story["fix_round"]:
            here += f", fix round {story['fix_round']}"
    position = list(STEP_NAMES).index(story["stage"])
    steps_after = len(STEP_NAMES) - position - 1
    return ["done"] * position + [here] + [later] * steps_after


def _show_running(status: Status) -> list[str]:
    items = []
    for job in status.running:
        agent = f"by the {_tidy(job['agent']).lower()}, " if job["agent"] else ""
        note = f"{agent}since {show_time(job['claimed_at'])}"
        if job["interruptions"]:
            note += ", continued after an interruption"
        items.append(_show_entry(job, note, ORDER_UNDER_WAY))
    items += [_show_entry(job, "queued", ORDER_UNDER_WAY) for job in status.queued]
    # A step that a stopped runner left behind goes on at the next start.
    has_work = status.running or _can_any_start(status.queued)
    if has_work and not status.runner_is_on and not status.wait:
        reminder = "<p>The runner is off. Start it with <code>factory run</code></p>"
        items.insert(0, reminder)
    return items


def _show_changes(status: Status) -> str:
    since = f"since {show_time(status.viewed_at)}" if status.viewed_at else "so far"
    rows = "".join(
        f"<li><span class='soft'>{show_time(change['at'])}</span> "
        f"{escape(change['subject'])}: {escape(change['what'][:300])}</li>"
        for change in status.changes[:CHANGES_SHOWN]
    )
    more = (
        f'<p class="soft">Only the newest {CHANGES_SHOWN} are shown.</p>'
        if len(status.changes) > CHANGES_SHOWN
        else ""
    )
    return _section(
        f"Changed {since}",
        "What has happened in the factory, newest first.",
        [f'<div class="item"><ul>{rows}</ul>{more}</div>'] if rows else [],
    )


def _show_done(stories: Rows) -> str:
    """Show the finished stories. The class hides each one until it is opened."""
    shown = "".join(_show_finished(story) for story in stories)
    return f'<section class="done"><h2>Done</h2>{shown}</section>'


def _show_finished(story: dict[str, Any]) -> str:
    return _show_entry(
        story,
        f"{_name_ending(story['approved'])} {show_time(story['happened_at'])}",
        ORDER_WHEN_FINISHED,
        pull_request=_show_link(story["pull_request"]),
    )


def _name_ending(story: dict[str, Any]) -> str:
    if story["awaits_final_yes"]:
        return BUILT
    return "merged" if story["merged"] else "ended without merging"


def _show_examples(examples: Rows) -> str:
    if not examples:
        return ""
    rows = "".join(
        f"<li>{escape(row['epic'])}: {row['passed']} passed, {row['failed']} failed, "
        f"{row['total'] - row['passed'] - row['failed']} not checked</li>"
        for row in examples
    )
    return _section(
        "Hidden examples",
        "How many hidden tests passed for each effort.",
        [f'<div class="item"><ul>{rows}</ul></div>'],
    )


def _show_costs(title: str, line: str, rows: Rows, links: str = "") -> str:
    """Show a table of costs. The links are markup that stands above it."""
    if not rows:
        return ""
    # A column nobody has spent on only makes the table harder to read.
    columns = [name for name in COST_COLUMNS if any(row[name] for row in rows)]
    head = "".join(f"<th>{COST_COLUMNS[name]}</th>" for name in columns)
    body = "".join(
        f"<tr><td>{escape(_capitalize(row['name']))}</td><td>{row['tokens']:,}</td>"
        + "".join(f"<td>{_show_money(row[name])}</td>" for name in columns)
        + "</tr>"
        for row in rows
    )
    return _section(
        title,
        line,
        [
            links,
            '<div class="item scroll"><table>'
            f"<tr><th></th><th>Tokens</th>{head}</tr>{body}</table></div>",
        ],
    )


def _show_entry(
    entry: dict[str, Any],
    note: str,
    order: tuple[str, ...],
    question: str = "",
    pull_request: str = "",
) -> str:
    """Show an entry of a story, with its parts in this order.

    The question and pull request are markup.
    """
    if place := entry["place"]:
        note += f", story {place['position']} of {place['total']} in a row"
    is_stuck = entry["state"] == "blocked"
    parts = {
        "question": _show_part(
            "Why it is stuck" if is_stuck else "What needs your answer", question
        ),
        "steps": _show_part("Steps", _show_path(entry)),
        "pull_request": _show_part("Pull request", pull_request),
    }
    label = _add_project("Story", entry)
    # Only one entry of a story opens from the map.
    if "approved" not in entry:
        shown = "".join(parts.get(name, "") for name in order)
        return _item(entry["name"], note, shown, label)
    story = entry["approved"]
    parts |= _show_breakdown(story["body"])
    change = _show_change(story["body"])
    parts["change"] = _show_hidden_part("Before and after", change)
    content = (
        _show_top(entry, has_question=question != "")
        + "".join(parts.get(name, "") for name in order)
        + _show_rest(story["body"])
        + _show_story_cost(story)
    )
    # The id never changes, so a reload shows the same story after it moved on.
    item_id = f"story-{entry['story_id']}"
    return _item(entry["name"], note, content, label, item_id)


def _show_part(title: str, content: str) -> str:
    """Show a part of a story. Home shows it too, but without its heading."""
    if not content:
        return ""
    return f'<div class="part"><h4 class="when-opened">{title}</h4>{content}</div>'


def _show_hidden_part(title: str, content: str) -> str:
    """Show a part that is only there while its story is opened."""
    return f'<div class="part when-opened"><h4>{title}</h4>{content}</div>'


def _show_breakdown(body: dict[str, Any]) -> dict[str, str]:
    """Show the parts that explain a story, or one line if it has none."""
    if not _explains_itself(body):
        line = f'<p class="part when-opened">{ABOUT_OLDER_STORIES}</p>'
        return {"explanation": line}
    explanation = f'<div class="simple">{escape(body["explanation"])}</div>'
    choices = "".join(_show_choice(choice) for choice in body["choices"])
    signs = _show_value(body["worked_when"])
    return {
        "explanation": _show_hidden_part(PART_LABELS["explanation"], explanation),
        "choices": _show_hidden_part("Choices", choices or f"<p>{NO_CHOICES}</p>"),
        "worked_when": _show_hidden_part(PART_LABELS["worked_when"], signs),
    }


def _show_choice(choice: dict[str, str]) -> str:
    pick = {CHOICE_LABELS[name]: choice[name] for name in ("pick", "pick_means")}
    return (
        f'<div class="choice"><b>{escape(choice["question"])}</b>{_show_fields(pick)}'
        f"<details><summary>{CHOICE_LABELS['alternative']}</summary>"
        f"<p>{escape(choice['alternative'])}</p>"
        f"<p>{escape(choice['alternative_means'])}</p></details></div>"
    )


def _show_rest(body: dict[str, Any]) -> str:
    """Show what was approved and has no other place in an opened story."""
    shown_above = {"outcome", "before", "after"}
    if _explains_itself(body):
        shown_above |= {"explanation", "choices", "worked_when"}
    rest = {name: body[name] for name in body if name not in shown_above}
    return (
        '<details class="part when-opened">'
        "<summary><h4>The rest of what you approved</h4></summary>"
        f"{_show_fields(_label_fields(rest))}</details>"
    )


def _show_story_cost(story: dict[str, Any]) -> str:
    has_cost = any(story[name] is not None for name in KINDS_OF_COST)
    note = f'<p class="soft">{ABOUT_STORY_COST}</p>' if has_cost else ""
    title = "What it cost" if story["finished"] else "What it cost so far"
    return _show_hidden_part(title, f"<p>{_show_spent(story)}</p>{note}")


def _item(
    name: str, note: str, content: str, label: str = "", item_id: str = ""
) -> str:
    """Show one entry. The content is markup, the name and note are not."""
    shown_id = f' id="{item_id}"' if item_id else ""
    return (
        f'<div class="item"{shown_id}><h3>{_show_label(label)}{escape(name)} '
        f'<span class="soft">· {escape(note)}</span></h3>{content}</div>'
    )


def _show_fields(fields: dict[str, Any]) -> str:
    return (
        "<dl>"
        + "".join(
            f"<dt>{escape(_tidy(name))}</dt><dd>{_show_value(value)}</dd>"
            for name, value in fields.items()
        )
        + "</dl>"
    )


def _show_value(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return "<ul>" + "".join(f"<li>{_show_value(v)}</li>" for v in value) + "</ul>"
    if isinstance(value, dict):
        return _show_fields(value)
    return escape(str(value))


def _show_commands(item: str, note: str = "") -> str:
    return (
        f"<p><code>factory approve {item}</code> "
        f'<code>factory decline {item} "reason"</code> '
        f'<span class="soft">{note}</span></p>'
    )


def _show_change_command(item: str) -> str:
    return (
        f'<p><code>factory change {item} "what to change"</code> '
        f'<span class="soft">{ABOUT_CHANGE}</span></p>'
    )


def _show_link(address: str | None) -> str:
    if not address or not address.startswith("https://"):
        return ""
    return (
        f'<p><a href="{escape(address)}">Pull request</a></p>'
        f'<p class="soft when-opened">{ABOUT_PULL_REQUEST}</p>'
    )


def show_time(moment: datetime) -> str:
    return moment.astimezone().strftime("%a %b %-d, %H:%M")


def _show_duration(duration: timedelta) -> str:
    minutes, seconds = divmod(round(duration.total_seconds()), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


def _show_money(amount: Any) -> str:
    return _show_dollars(amount) if amount else "–"


def _show_dollars(amount: Any) -> str:
    return f"${amount:,.2f}"


def _tidy(name: str) -> str:
    return _capitalize(name.replace("_", " "))


def _capitalize(text: str) -> str:
    # str.capitalize would also lower the rest, which spoils names.
    return text[:1].upper() + text[1:]
