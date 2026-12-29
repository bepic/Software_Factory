"""What the owner answered to the question about size, and what agents hear of it.

The owner can approve, approve with a remark, or ask for a change. A change is
stored as an approval whose reason starts with fixed words, so the ledger needs
nothing new for it.
"""

from typing import Any

CHANGE_OPENING = "Change before the review: "
# The ledger stores this as the reason when the owner approves without a note.
NO_NOTE = "Approved"


def find_change(result: str, reason: str) -> str | None:
    """Return the change that an answer to the question about size asks for."""
    if result != "passed" or not reason.startswith(CHANGE_OPENING):
        return None
    return reason.removeprefix(CHANGE_OPENING)


def find_requested_change(verdicts: list[dict[str, Any]]) -> str | None:
    """Return the change that the owner asked for in this story."""
    answer = _find_size_answer(verdicts)
    return find_change(answer["result"], answer["reason"]) if answer else None


def tell_lead(verdicts: list[dict[str, Any]]) -> dict[str, str]:
    """Return what the lead's task adds from the owner."""
    change = find_requested_change(verdicts)
    if change is None:
        return {}
    return _add_from_owner(
        f"The owner asked for this change before the review: {change}. "
        "Make it, or keep it if it is already made."
    )


def tell_reviewer(verdicts: list[dict[str, Any]]) -> dict[str, str]:
    """Return what the reviewer's task adds from the owner."""
    change = find_requested_change(verdicts)
    if change is not None:
        return _add_from_owner(
            f"The owner asked for this change before the review: {change}. "
            "Check that it was made. Answer `failed` if it wasn't."
        )
    answer = _find_size_answer(verdicts)
    if answer is None or answer["reason"] == NO_NOTE:
        return {}
    return _add_from_owner(
        f"The owner approved the size with this remark: {answer['reason']}. "
        "It is not a request. Don't answer `failed` only because of it."
    )


def _find_size_answer(verdicts: list[dict[str, Any]]) -> dict[str, Any] | None:
    # A story has one job at a time, so an answer directly follows its question.
    for question, answer in zip(verdicts, verdicts[1:], strict=False):
        if "asked_about_size" in question["evidence"] and answer["from_owner"]:
            return answer
    return None


def _add_from_owner(text: str) -> dict[str, str]:
    return {"from_the_owner": text}
