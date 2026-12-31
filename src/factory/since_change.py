"""Works out how stories went after a change to the factory itself.

Stories and changes always come newest first here.
"""

from collections import Counter

from factory.status import Rows
from factory.step_names import STEP_NAMES
from factory.trouble import find_troubles, list_broken_stages

# How many stories on each side of a change are compared, and how many it takes.
MOST_STORIES = 5
FEWEST_STORIES = 3


def split_at_last_change(changes: Rows, done: Rows) -> tuple[Rows, Rows]:
    """Return the finished stories that began after the last change, and the others."""
    if not changes:
        return [], done
    recorded_at = changes[0]["recorded_at"]
    since = [story for story in done if story["began_at"] > recorded_at]
    return since, [story for story in done if story["began_at"] <= recorded_at]


def is_broken_since(since: Rows, before: Rows) -> bool:
    """Say if most stories have trouble since the change, but hardly any had before."""
    since, before = since[:MOST_STORIES], before[:MOST_STORIES]
    return (
        min(len(since), len(before)) >= FEWEST_STORIES
        and _count_troubled(since) * 2 > len(since)
        and _count_troubled(before) <= 1
    )


def describe_break(since: Rows, before: Rows) -> list[str]:
    """Say what broke since the change, how it was before, and the newest reason."""
    since, before = since[:MOST_STORIES], before[:MOST_STORIES]
    troubled = _count_troubled(since)
    is_all = troubled == len(since)
    who = f"All {troubled}" if is_all else f"{troubled} of {len(since)}"
    quiet = len(before) - _count_troubled(before)
    earlier = (
        "everything ran well"
        if quiet == len(before)
        else f"{quiet} of {len(before)} stories ran without trouble"
    )
    newest = next(troubles for story in since if (troubles := find_troubles(story)))
    return [
        f"{who} stories since then had trouble{_describe_steps(since)}.",
        f"Before it, {earlier}.",
        f"Last time: {newest[-1][1]}",
    ]


def _count_troubled(stories: Rows) -> int:
    return sum(bool(find_troubles(story)) for story in stories)


def _describe_steps(stories: Rows) -> str:
    """Say at which steps stories had trouble, the most frequent one first."""
    counts = Counter(
        STEP_NAMES[stage] for story in stories for stage in list_broken_stages(story)
    )
    if len(counts) == 1:
        return f", each time at {next(iter(counts))}"
    return ": " + ", ".join(f"{step} {count}" for step, count in counts.most_common())
