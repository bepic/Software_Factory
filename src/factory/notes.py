"""What an agent lists for the owner when the factory accepts its work."""

import re

# Postgres can't store a null character or half of a character.
UNSTORABLE = re.compile(r"[\0\ud800-\udfff]")
REPLACEMENT = "\N{REPLACEMENT CHARACTER}"


def clean_notes(notes: list[str]) -> list[str]:
    """Leave out empty notes, and replace what the database can't store."""
    return [UNSTORABLE.sub(REPLACEMENT, note) for note in notes if note.strip()]
