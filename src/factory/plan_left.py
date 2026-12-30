"""Works out if the Claude plan lasts, from what Claude reported about it."""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

from factory.status import Rows

PERIODS = {"five_hour": timedelta(hours=5), "seven_day": timedelta(days=7)}
# Earlier than this share of a period, a few minutes of work would decide the pace.
SHARE_BEFORE_PACE = 0.1

MOST_STORIES = 5
FEWEST_STORIES = 3
# Claude seems to report whole percentages, so less than this says too little.
FEWEST_POINTS = 3
HIGHEST_ESTIMATE = 20


def count_percentage_left(used: float) -> int:
    # Claude can report a little over 100%.
    return max(0, 100 - round(used * 100))


def describe_pace(kind: str, report: dict[str, Any], now: datetime) -> str:
    """Say if the plan lasts until its refill when the owner goes on like this."""
    used = report[f"{kind}_used"]
    start = _find_start(kind, report[f"{kind}_resets_at"])
    elapsed = report["reported_at"] - start
    if elapsed < PERIODS[kind] * SHARE_BEFORE_PACE:
        return "Too early to say if it lasts until then."
    # Compared without dividing, because nothing may have been used yet.
    if elapsed >= PERIODS[kind] * used:
        return "At your pace so far, it lasts until then."
    runs_out = _round_to_ten_minutes(start + elapsed / used)
    day, clock = describe_day(runs_out, now), describe_clock(runs_out)
    return f"At your pace so far, it runs out {day} at about {clock}."


def describe_stories_left(reports: Rows, done: Rows, left: int) -> str:
    """Say for how many stories the week is enough, or nothing after too few stories.

    The newest report comes last, and the newest finished story first.
    """
    reports = [report for report in reports if report["seven_day_used"] is not None]
    since = reports[0]["reported_at"]
    counted = [story for story in done if story["began_at"] > since][:MOST_STORIES]
    if len(counted) < FEWEST_STORIES:
        return ""
    newest_end, oldest_end = counted[0]["happened_at"], counted[-1]["happened_at"]
    ends = [story["happened_at"] for story in done]
    since = max([since, *(end for end in ends if end < oldest_end)])
    points = _count_points_used(reports, since, newest_end)
    if points < FEWEST_POINTS:
        return f"Your last {len(counted)} stories used too little of it to estimate."
    return _describe_estimate(int(left * len(counted) / points))


def describe_day(moment: datetime, now: datetime) -> str:
    """Name a day as today, a weekday within the next 6 days, or a date."""
    moment = moment.astimezone()
    days = (moment.date() - now.astimezone().date()).days
    if days == 0:
        return "today"
    return moment.strftime("%A" if 0 < days <= 6 else "%b %-d")


def describe_clock(moment: datetime) -> str:
    moment = moment.astimezone()
    return moment.strftime("%-I:%M %p" if moment.minute else "%-I %p")


def _find_start(kind: str, refill: datetime) -> datetime:
    # In local time, Python would be an hour off when the clocks change in between.
    return refill.astimezone(UTC) - PERIODS[kind]


def _round_to_ten_minutes(moment: datetime) -> datetime:
    return datetime.fromtimestamp(round(moment.timestamp() / 600) * 600, UTC)


def _count_points_used(reports: Rows, since: datetime, until: datetime) -> float:
    """Return the percentage points of the week used between two moments."""
    before = [report for report in reports if report["reported_at"] <= since]
    during = [report for report in reports if since < report["reported_at"] <= until]
    used = sum(_measure_growth(*pair) for pair in pairwise(before[-1:] + during))
    # Without rounding, 58 minus 55 is a little less than 3.
    return round(used * 100, 6)


def _measure_growth(earlier: dict[str, Any], later: dict[str, Any]) -> float:
    """Return the share used between two reports, from zero in a new week."""
    start = _find_start("seven_day", later["seven_day_resets_at"])
    used_before, used = earlier["seven_day_used"], later["seven_day_used"]
    is_new_week = used < used_before or earlier["reported_at"] < start
    return used if is_new_week else used - used_before


def _describe_estimate(stories: int) -> str:
    if stories > HIGHEST_ESTIMATE:
        return f"Enough for more than {HIGHEST_ESTIMATE} more stories."
    if stories < 1:
        return "Enough for less than one more story."
    noun = "story" if stories == 1 else "stories"
    return f"Enough for about {stories} more {noun}."
