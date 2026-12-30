"""Reads what Claude reports about how full the owner's allowance is."""

import time
from datetime import UTC, datetime
from typing import Any

from factory.ledger import AllowanceReport

# A little over 100% can be right. Far more is some other kind of number.
HIGHEST_SHARE = 2
# The longest allowance lasts a week. The extra day is for clocks that differ.
LONGEST_SECONDS_AHEAD = 8 * 24 * 3600


def read_allowance(windows: Any) -> AllowanceReport | None:
    """Return the allowances that make sense, or None if there are none.

    The numbers are only for the owner to see, so an odd one never fails a run.
    """
    if not isinstance(windows, dict):
        return None
    five_hour = _read_window(windows.get("five_hour"))
    seven_day = _read_window(windows.get("seven_day"))
    if five_hour is None and seven_day is None:
        return None
    return AllowanceReport(*(five_hour or (None, None)), *(seven_day or (None, None)))


def _read_window(window: Any) -> tuple[float, datetime] | None:
    """Return the share used and the reset time of one allowance."""
    if not isinstance(window, dict):
        return None
    used, resets_at = window.get("utilization"), window.get("resetsAt")
    if not _is_between(used, 0, HIGHEST_SHARE):
        return None
    if not _is_between(resets_at, 1, time.time() + LONGEST_SECONDS_AHEAD):
        return None
    return float(used), datetime.fromtimestamp(resets_at, UTC)


def _is_between(value: Any, lowest: float, highest: float) -> bool:
    # Python counts True as the number 1.
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    return is_number and lowest <= value <= highest
