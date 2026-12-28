"""Writes the status page. It is made from the ledger, so nobody edits it."""

import os
import re
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any

import psycopg

from factory.status import CHANGES_SHOWN, Rows, Status, read_status
from factory.story_parts import find_unusable_parts

STYLE = """
:root { color-scheme: light dark; --line: light-dark(#d9d9d4, #3b3b38);
  --soft: light-dark(#66665f, #a3a39b); --mark: light-dark(#a34700, #ffab66);
  --box: light-dark(#f6f6f3, #242422); }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 60rem; margin: 2rem auto;
  padding: 0 1rem; }
h1 { font-size: 1.5rem; margin: 0; } h2 { font-size: 1.15rem; margin: 2.25rem 0 .5rem; }
h3 { font-size: 1rem; margin: 0; } h4 { font-size: 1rem; margin: 1rem 0 0; }
.summary { display: flex; flex-wrap: wrap; gap: .25rem 1.5rem; margin: .75rem 0; }
.summary b { font-size: 1.25rem; } .urgent b { color: var(--mark); }
.soft { color: var(--soft); } .item { background: var(--box); border-radius: 6px;
  padding: .75rem 1rem; margin: .5rem 0; overflow-wrap: anywhere; }
.item p { margin: .35rem 0; } dl { margin: .35rem 0; }
dt { color: var(--soft); font-size: .9rem; } dd { margin: 0 0 .35rem; }
code { background: light-dark(#e9e9e4, #333330); padding: .15rem .4rem;
  border-radius: 4px; user-select: all; }
.scroll { overflow-x: auto; } table { border-collapse: collapse; width: 100%; }
th, td { text-align: right; padding: .3rem .6rem; border-bottom: 1px solid var(--line);
  white-space: nowrap; font-variant-numeric: tabular-nums; }
th:first-child, td:first-child { text-align: left; white-space: normal; }
ul { padding-left: 1.2rem; margin: .5rem 0; }
.path { list-style: none; padding: 0; margin: .35rem 0; font-size: .9rem; }
.path > li { padding: .2rem 0 .2rem 1.2rem; }
.path [aria-current] { font-weight: 600; }
summary { cursor: pointer; list-style-position: outside; }
.attempt { font-weight: 400; margin: .5rem 0; padding-left: .75rem;
  border-left: 2px solid var(--line); white-space: pre-wrap; }
.stories { list-style: none; padding: 0; }
.stories > li { padding: .1rem 0 .1rem .75rem; margin: .6rem 0;
  border-left: 2px solid var(--line); }
.stories a { display: block; color: inherit; text-decoration: none; }
/* Only the story's name is underlined. More than that makes the map hard to read. */
.stories a > :last-child { text-decoration: underline; }
.when-opened { display: none; }
:target > .when-opened { display: block; }
/* A browser that doesn't know :has() skips this rule and shows the whole page. */
body:has(> .item:target) > :not(h1, :target) { display: none; }
"""

# A dot inside an amount or before a small letter, as in "e.g. this", ends nothing.
FIRST_SENTENCE = re.compile(r""".*?[.!?]["')\]]*(?=\s+[^\sa-z])""", re.DOTALL)

# A reload would close the step someone is reading.
SCRIPT = """
setInterval(() => {
  if (!document.querySelector("details[open]")) location.reload();
}, 30000);
"""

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

# The stages of a story in order, in the owner's words.
STEP_NAMES = {
    "architecture_check": "Check against decisions",
    "test_writing": "Write tests",
    "building": "Build",
    "reviewing": "Review",
    "demo": "Pull request and demo",
    "merging": "Merge",
    "architecture_record": "Record what changed",
}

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
    waiting_count = (
        len(waiting) + len(status.proposals) + len(status.examples_to_confirm)
    )
    sections = [
        _summarize(status, waiting_count, len(blocked) + len(status.drift)),
        _section("What we are building and why", _show_work(status.approved_work)),
        _section(
            "Waiting on you",
            [_show_job(job) for job in waiting]
            + [_show_proposal(proposal) for proposal in status.proposals]
            + [_show_example(example) for example in status.examples_to_confirm],
        ),
        _section(
            "Blocked",
            [_show_job(job) for job in blocked]
            + [_show_drift(flag) for flag in status.drift],
        ),
        _section("Running", _show_running(status)),
        _show_changes(status),
        _section("Done", [_show_done(story) for story in status.done]),
        _show_examples(status.examples),
        _show_costs("Cost by workstream", status.workstream_costs),
        _show_costs("Cost by story", status.story_costs),
        _show_costs("Cost by stage", status.stage_costs),
    ]
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>({waiting_count}) Factory status</title><style>{STYLE}</style>"
        f"<script>{SCRIPT}</script></head>"
        f"<body><h1>Factory status</h1>"
        f'<div class="soft">Written {_show_time(now)}</div>'
        f"{''.join(sections)}</body></html>\n"
    )


def _link_stories(status: Status) -> None:
    """Give each story on the map one entry to open, and that entry its extra lines."""
    # A queued story with a mismatch has no other entry. A finished story opens under
    # "Done" or not at all.
    mismatches = [flag for flag in status.drift if flag["state"] in CURRENT_STATES]
    listed = status.stopped_jobs + status.running + status.queued + status.done
    entries: dict[int, dict[str, Any]] = {}
    for entry in listed + mismatches:
        entries.setdefault(entry["story_id"], entry)
    work = status.approved_work
    efforts = {entry["id"]: entry["name"] for entry in work if entry["kind"] == "epic"}
    for story in [entry for entry in work if entry["kind"] == "story"]:
        opened = entries.get(story["id"])
        story["has_entry"] = opened is not None
        if opened:
            other_mismatches = [
                flag["detail"]
                for flag in status.drift
                if flag["story_id"] == story["id"] and flag is not opened
            ]
            opened["when_opened"] = _show_when_opened(
                story, efforts.get(story["parent_id"]), other_mismatches
            )


def _show_when_opened(
    story: dict[str, Any], effort: str | None, mismatches: list[str]
) -> str:
    """Show the lines that an entry only has while its story is opened."""
    shown_effort = f"Effort: {escape(effort)}" if effort else "No effort"
    shown_mismatches = "".join(
        f"<p>Doesn't match git: {escape(mismatch)}</p>" for mismatch in mismatches
    )
    return (
        '<div class="when-opened">'
        f'<p><a href="#map-{story["id"]}">Back to the map</a></p>'
        f"<p><b>{escape(_find_outcome(story['body']))}</b></p>"
        f'<p class="soft">{shown_effort}</p>{shown_mismatches}</div>'
    )


def _summarize(status: Status, waiting: int, blocked: int) -> str:
    counts = [
        ("waiting on you", waiting, waiting > 0),
        ("blocked", blocked, blocked > 0),
        ("running", len(status.running), False),
        ("queued", len(status.queued), False),
    ]
    shown = "".join(
        f'<span class="{"urgent" if urgent else ""}"><b>{count}</b> {name}</span>'
        for name, count, urgent in counts
    )
    return f'<div class="summary">{shown}</div>'


def _section(title: str, items: list[str]) -> str:
    content = "".join(items) or '<p class="soft">Nothing.</p>'
    return f"<h2>{title}</h2>{content}"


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
        groups.append(_show_group("Efforts without a goal", shown))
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


def _show_group(title: str, content: str) -> str:
    """Show a group of work. The content is markup, the title is not."""
    return f'<div class="item"><h3>{escape(title)}</h3>{content}</div>'


def _show_goal(goal: dict[str, Any], efforts: Rows, stories: Rows) -> str:
    shown = _show_efforts(efforts, stories) or '<p class="soft">No efforts yet</p>'
    return _show_group(f"Goal: {goal['name']}", _show_text(goal["body"]) + shown)


def _show_text(body: dict[str, Any]) -> str:
    return "".join(f"<div>{_show_value(value)}</div>" for value in body.values())


def _show_efforts(efforts: Rows, stories: Rows) -> str:
    return "".join(
        _show_effort(effort, _list_parts(effort, stories)) for effort in efforts
    )


def _show_effort(effort: dict[str, Any], stories: Rows) -> str:
    progress = _count_stories(stories) if stories else "No stories yet"
    return (
        f"<h4>Effort: {escape(effort['name'])}</h4>{_show_text(effort['body'])}"
        f'<div class="soft">{progress}</div>{_show_stories(stories)}'
    )


def _count_stories(stories: Rows) -> str:
    endings = [_name_ending(story) for story in stories if story["finished"]]
    merged = endings.count("merged")
    counts = [f"{merged} merged", f"{len(stories) - len(endings)} under way"]
    if len(endings) > merged:
        counts.append(f"{len(endings) - merged} ended without merging")
    return " · ".join(counts)


def _show_stories(stories: Rows) -> str:
    rows = "".join(
        f'<li id="map-{story["id"]}">'
        f'<div class="soft">{_describe_state(story)}</div>{_show_promise(story)}</li>'
        for story in stories
    )
    return f'<ul class="stories">{rows}</ul>' if rows else ""


def _show_promise(story: dict[str, Any]) -> str:
    """Show what the owner gets, as a link if the story has an entry to open."""
    promise = (
        f"<div><b>{escape(_find_outcome(story['body']))}</b></div>"
        f"<div>{escape(story['name'])}</div>"
    )
    if not story["has_entry"]:
        return promise
    return f'<a href="#story-{story["id"]}">{promise}</a>'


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
    details = {name: evidence[name] for name in ("before", "after") if name in evidence}
    declined = (
        "sends it back to the lead" if job["stage_if_declined"] else "ends the story"
    )
    return _show_entry(
        job,
        f"since {_show_time(job['recorded_at'])}",
        _show_path(job)
        + f"<p>{escape(job['reason'][:1500])}</p>"
        + _show_problems(problems)
        + _show_fields(details)
        + _show_link(evidence.get("pull_request"))
        + _show_commands(f"j{job['job_id']}", f"Declining {declined}."),
    )


def _show_problems(problems: list[str]) -> str:
    rows = "".join(f"<li>{escape(problem)}</li>" for problem in problems)
    return f"<ul>{rows}</ul>" if rows else ""


def _show_proposal(proposal: dict[str, Any]) -> str:
    replaced = proposal["replaced_body"]
    body = _show_body(proposal["body"])
    reason = f"<p>{escape(proposal['reason'])}</p>"
    # A story that explains itself opens with what the owner gets.
    is_explained = _explains_itself(proposal["body"])
    return _item(
        f"{'Change' if replaced else 'New'} {proposal['kind']}: {proposal['name']}",
        f"from {proposal['author']}, {_show_time(proposal['proposed_at'])}",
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
    shown = body | {
        "unsure_about": body["unsure_about"] or "Nothing the planner knows of",
        "choices": choices or "No choices to make",
    }
    labeled = {label: shown[name] for name, label in PART_LABELS.items()}
    # A field the planner added is still something the owner approves.
    others = {name: body[name] for name in body if name not in PART_LABELS}
    return labeled | others


def _show_example(example: dict[str, Any]) -> str:
    item = f"e{example['id']}"
    return _item(
        "Confirm a hidden test",
        f"for {example['epic']}",
        f"<p>Read it with <code>factory show {item}</code></p>" + _show_commands(item),
    )


def _show_drift(flag: dict[str, Any]) -> str:
    note = f"doesn't match git, found {_show_time(flag['found_at'])}"
    detail = f"<p>{escape(flag['detail'])}</p>"
    # A branch that belongs to no story has no path.
    if not flag["name"]:
        return _item("Git", note, detail)
    return _show_entry(flag, note, _show_path(flag) + detail)


def _show_path(story: dict[str, Any]) -> str:
    """Show the steps of a story, given its stage, state, fix round and attempts."""
    steps = "".join(
        f"<li{' aria-current="step"' if state.startswith('current') else ''}>"
        + _show_step(
            f'{STEP_NAMES[stage]}: <span class="soft">{state}</span>',
            [attempt for attempt in story["attempts"] if attempt["stage"] == stage],
        )
        + "</li>"
        for stage, state in zip(STEP_NAMES, _list_step_states(story), strict=True)
    )
    return f'<ol class="path">{steps}</ol>'


def _show_step(title: str, attempts: Rows) -> str:
    """Show a step, which can be opened if it has attempts. The title is markup."""
    if not attempts:
        return title
    shown = "".join(
        _show_attempt(number, attempt) for number, attempt in enumerate(attempts, 1)
    )
    return f"<details><summary>{title}</summary>{shown}</details>"


def _show_attempt(number: int, attempt: dict[str, Any]) -> str:
    facts = [f"fix round {attempt['fix_round']}"] if attempt["fix_round"] else []
    facts += [_show_duration(attempt["duration"]), *_list_costs(attempt)]
    return (
        f'<div class="attempt"><b>Attempt {number}: {ENDINGS[attempt["result"]]}</b> '
        f'<span class="soft">· {" · ".join(facts)}</span>'
        f"<p>{escape(attempt['reason'])}</p>"
        f"{_show_problems(attempt['problems'])}{_show_explanation(attempt)}"
        f"{_show_answer(attempt)}</div>"
    )


def _show_explanation(attempt: dict[str, Any]) -> str:
    if not attempt["explanation"]:
        return ""
    author = _tidy(attempt["agent"]).lower()
    return f"<p><b>The {author}'s explanation:</b> {escape(attempt['explanation'])}</p>"


def _list_costs(attempt: dict[str, Any]) -> list[str]:
    costs = [
        f"{label} {_show_dollars(attempt[name])}"
        for name, label in KINDS_OF_COST.items()
        if attempt[name] is not None
    ]
    return costs or ["No cost recorded"]


def _show_answer(attempt: dict[str, Any]) -> str:
    if not attempt["answer"]:
        return ""
    answer = ANSWERS[attempt["answer"]]
    return f"<p><b>{answer}:</b> {escape(attempt['answer_reason'])}</p>"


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
        note = f"{agent}since {_show_time(job['claimed_at'])}"
        items.append(_show_entry(job, note, _show_path(job)))
    items += [_show_entry(job, "queued", _show_path(job)) for job in status.queued]
    if items and not status.runner_is_on:
        reminder = "<p>The runner is off. Start it with <code>factory run</code></p>"
        items.insert(0, reminder)
    return items


def _show_changes(status: Status) -> str:
    since = f"since {_show_time(status.viewed_at)}" if status.viewed_at else "so far"
    rows = "".join(
        f"<li><span class='soft'>{_show_time(change['at'])}</span> "
        f"{escape(change['subject'])}: {escape(change['what'][:300])}</li>"
        for change in status.changes
    )
    more = (
        f'<p class="soft">Only the newest {CHANGES_SHOWN} are shown.</p>'
        if len(status.changes) == CHANGES_SHOWN
        else ""
    )
    return _section(f"Changed {since}", [f"<ul>{rows}</ul>{more}"] if rows else [])


def _show_done(story: dict[str, Any]) -> str:
    return _show_entry(
        story,
        f"{_name_ending(story)} {_show_time(story['happened_at'])}",
        _show_path(story)
        + _show_fields({"before": story["before"], "after": story["after"]})
        + _show_link(story["pull_request"]),
    )


def _name_ending(story: dict[str, Any]) -> str:
    return "merged" if story["merged"] else "ended without merging"


def _show_examples(examples: Rows) -> str:
    if not examples:
        return ""
    rows = "".join(
        f"<li>{escape(row['epic'])}: {row['passed']} passed, {row['failed']} failed, "
        f"{row['total'] - row['passed'] - row['failed']} not checked</li>"
        for row in examples
    )
    return _section("Hidden examples", [f"<ul>{rows}</ul>"])


def _show_costs(title: str, rows: Rows) -> str:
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
        [
            f'<div class="scroll"><table><tr><th></th><th>Tokens</th>{head}</tr>'
            f"{body}</table></div>"
        ],
    )


def _show_entry(story: dict[str, Any], note: str, content: str) -> str:
    """Show an entry of a story. Only one of them opens from the map."""
    if "when_opened" not in story:
        return _item(story["name"], note, content)
    # The id never changes, so a reload shows the same story after it moved on.
    item_id = f"story-{story['story_id']}"
    return _item(story["name"], note, story["when_opened"] + content, item_id)


def _item(name: str, note: str, content: str, item_id: str = "") -> str:
    """Show one entry. The content is markup, the name and note are not."""
    shown_id = f' id="{item_id}"' if item_id else ""
    return (
        f'<div class="item"{shown_id}><h3>{escape(name)} '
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


def _show_link(address: str | None) -> str:
    if not address or not address.startswith("https://"):
        return ""
    return f'<p><a href="{escape(address)}">Pull request</a></p>'


def _show_time(moment: datetime) -> str:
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
