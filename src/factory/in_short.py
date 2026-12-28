"""The one sentence in which an agent tells the owner how its work went."""

import re
import unicodedata
from typing import Any

MAX_CHARACTERS = 140
REQUIREMENT = (
    "One sentence for the owner, who doesn't read code: what you did or found, and "
    "what it means for them. If you didn't pass it, say why. "
    f"At most {MAX_CHARACTERS} characters. No names of files, functions or tests."
)

SIGN_OF_CODE = re.compile(
    r"[`_]|\(\)|::|\.(?:py|md|sql|toml|json|html|css|js|yml|yaml|sh|txt|lock)\b"
)
# Control and format characters, line and paragraph separators, and halves of a
# character, which Postgres can't store.
UNUSABLE_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Cs"}


def find_usable_sentence(value: Any) -> str | None:
    """Return the sentence without spaces at its ends, or None if it can't be shown."""
    if not isinstance(value, str):
        return None
    if any(unicodedata.category(sign) in UNUSABLE_CATEGORIES for sign in value):
        return None
    sentence = value.strip()
    if not 1 <= len(sentence) <= MAX_CHARACTERS or SIGN_OF_CODE.search(sentence):
        return None
    return sentence
