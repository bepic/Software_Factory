"""What the owner reads about a step that was interrupted."""

from typing import Any

# At this many the step stops for the owner instead of starting again.
MOST_INTERRUPTIONS = 4
WHO_GIVES_COSTS = {"subscription": "Claude", "token_billed": "Copilot"}


def describe_giving_up(count: int) -> str:
    return (
        f"This step was interrupted {count} times. Approve to start it again without "
        "the unfinished files, or decline to end the story."
    )


def describe_interruptions(attempt: dict[str, Any]) -> str:
    """Say what the interruptions of a finished attempt mean, if there were any."""
    count = attempt["interruptions"]
    # After the last one it wasn't continued, which the attempt's reason says.
    if not 0 < count < MOST_INTERRUPTIONS:
        return ""
    times = "once" if count == 1 else f"{count} times"
    return (
        f"Interrupted {times}, then continued. This used no fix round. "
        "The time includes the pause."
    )


def describe_missing_cost(attempt: dict[str, Any]) -> str:
    if not attempt["interruptions"] or not attempt["runs_without_cost"]:
        return ""
    return (
        f"{WHO_GIVES_COSTS[attempt['billing']]} gave no cost for the interrupted "
        "part, so the real amount is higher."
    )
