"""What the owner reads about a Claude limit that the factory waits for."""

from datetime import timedelta
from typing import Any

# The 5 hour limit can't take longer than this to reset.
LONGEST_SHORT_WAIT = timedelta(hours=6)


def describe_wait(wait: dict[str, Any]) -> str:
    return f"Waiting for your {_name_kind(wait)}Claude limit"


def _name_kind(wait: dict[str, Any]) -> str:
    kind = wait["kind"] or ""
    is_long = wait["next_try_at"] - wait["hit_at"] > LONGEST_SHORT_WAIT
    if kind.startswith("seven_day") or is_long:
        return "weekly "
    return "5 hour " if kind == "five_hour" else ""
