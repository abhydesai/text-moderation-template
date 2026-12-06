"""Produces the text that is scored from the text as written."""

import unicodedata

_INVISIBLE_CATEGORIES = ("Cc", "Cf")


def normalise_text(text: str) -> str:
    """Remove invisible characters, apply NFKC and leave one space per whitespace run."""
    visible = "".join(
        character
        for character in text
        if character.isspace()
        or unicodedata.category(character) not in _INVISIBLE_CATEGORIES
    )
    composed = unicodedata.normalize("NFKC", visible)
    # `str.split` with no argument splits on the characters `str.isspace` accepts.
    return " ".join(composed.split())
