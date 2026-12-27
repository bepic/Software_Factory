"""The parts of a story from the planner, and who each of them is for."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

LONGEST_OUTCOME = 140
CHOICE_FIELDS = ("question", "pick", "pick_means", "alternative", "alternative_means")


@dataclass(frozen=True)
class Part:
    """What the planner must write in one field of a story."""

    is_usable: Callable[[Any], bool]
    requirement: str
    is_only_for_owner: bool = False


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _is_short_line(value: Any) -> bool:
    return (
        _is_text(value)
        and value.splitlines() == [value]
        and len(value) <= LONGEST_OUTCOME
    )


def _is_list_of_texts(value: Any) -> bool:
    return isinstance(value, list) and all(map(_is_text, value))


def _is_filled_list_of_texts(value: Any) -> bool:
    return _is_list_of_texts(value) and value != []


def _is_list_of_choices(value: Any) -> bool:
    return isinstance(value, list) and all(map(_is_choice, value))


def _is_choice(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == set(CHOICE_FIELDS)
        and all(map(_is_text, value.values()))
    )


STORY_PARTS = {
    "outcome": Part(
        _is_short_line,
        f"what the owner gets, on one line of at most {LONGEST_OUTCOME} characters",
        is_only_for_owner=True,
    ),
    "explanation": Part(
        _is_text, "a text that says it in simple words", is_only_for_owner=True
    ),
    "why_now": Part(
        _is_text, "a text that says why this comes next", is_only_for_owner=True
    ),
    "worked_when": Part(
        _is_filled_list_of_texts,
        "a list of at least one text, each a sign the owner will notice",
        is_only_for_owner=True,
    ),
    # Later agents get this one, so that they know where to be careful.
    "unsure_about": Part(
        _is_list_of_texts, "a list of texts, or an empty list if there is no doubt"
    ),
    "choices": Part(
        _is_list_of_choices,
        "a list of what was decided for the owner, or an empty list. Each has exactly "
        f"the texts {', '.join(CHOICE_FIELDS)}. The two that end in _means say what "
        "it means for the owner",
        is_only_for_owner=True,
    ),
    "before": Part(_is_text, "a text that says what the owner finds today"),
    "after": Part(_is_text, "a text that says what the owner finds when it is done"),
    "demoable": Part(
        lambda value: isinstance(value, bool),
        "true or false, for whether the owner can see the difference",
    ),
    "criteria": Part(
        _is_filled_list_of_texts,
        "a list of at least one text, each checkable from outside the code",
    ),
}


def find_unusable_parts(body: dict[str, Any]) -> list[str]:
    """Name each part that is missing or unusable, and say what it must be."""
    return [
        f"{name} must be {part.requirement}"
        for name, part in STORY_PARTS.items()
        if not part.is_usable(body.get(name))
    ]


def remove_owner_parts(body: dict[str, Any]) -> dict[str, Any]:
    """Leave out what was only written to help the owner decide."""
    return {
        name: value
        for name, value in body.items()
        if name not in STORY_PARTS or not STORY_PARTS[name].is_only_for_owner
    }
