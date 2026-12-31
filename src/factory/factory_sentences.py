"""What the factory itself says about a finished step, in one plain sentence."""

from typing import Any

from factory.step import NO_FIX_ROUNDS_LEFT

WENT_WRONG = "Something went wrong. Open this step to read what."
OTHER_QUESTION = "Open this step to read the question."
OTHER_RESULT = "Open this step to read what happened."

WORK_NOT_ACCEPTED = (
    "The factory didn't accept the work, and no fix rounds were left, so it asked you."
)

PASSED = {
    "architecture_check": "The architect found no conflict with what you decided.",
    "test_writing": (
        "The new tests failed, as they should, because nothing was built yet."
    ),
    "building": "All automatic checks passed.",
    "reviewing": "The reviewer found nothing that had to be fixed first.",
    "demo": "There was nothing to try, so it went on by itself.",
    "merging": "The change is now part of your factory.",
    "architecture_record": "The architect wrote down what changed.",
}
MERGED_IN_ROW = "It is in main. The factory you use changes only after your final yes."
TRIED_WITH_ROW = "You try it at the end, together with the rest of the row."
SENT_BACK = {
    "test_writing": (
        "The factory didn't accept the tests, so they went back to the test writer."
    ),
    "building": "The factory didn't accept the work, so it went back to the lead.",
    "reviewing": "The reviewer found something to fix, so it went back to the lead.",
    "demo": "A check on GitHub failed, so it went back to the lead.",
}
OUT_OF_FIX_ROUNDS = {
    "test_writing": WORK_NOT_ACCEPTED,
    "building": WORK_NOT_ACCEPTED,
    "reviewing": (
        "The reviewer found something to fix, but no fix rounds were left, so the "
        "factory asked you."
    ),
    "demo": (
        "A check on GitHub failed, and no fix rounds were left, so the factory "
        "asked you."
    ),
}
ASKED_ABOUT_SIZE = (
    "All automatic checks passed, but the change is large, so the factory asked you."
)
READY_TO_TRY = "It was ready for you to try."


def find_factory_sentence(attempt: dict[str, Any]) -> str:
    stage = attempt["stage"]
    match attempt["result"]:
        case "passed" if stage == "merging" and attempt["needs_final_yes"]:
            return MERGED_IN_ROW
        case "passed" if stage == "demo" and attempt["is_tried_with_row"]:
            return TRIED_WITH_ROW
        case "passed":
            return PASSED[stage]
        case "failed":
            return SENT_BACK.get(stage, OTHER_RESULT)
        case "waiting_on_owner":
            return _describe_question(attempt)
        case "blocked":
            return WENT_WRONG
    return OTHER_RESULT


def _describe_question(attempt: dict[str, Any]) -> str:
    stage = attempt["stage"]
    if attempt["reason"].endswith(NO_FIX_ROUNDS_LEFT):
        return OUT_OF_FIX_ROUNDS.get(stage, OTHER_QUESTION)
    if attempt["asked_about_size"]:
        return ASKED_ABOUT_SIZE
    # The demo has no other question of its own.
    return READY_TO_TRY if stage == "demo" else OTHER_QUESTION
