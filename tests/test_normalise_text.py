"""Rule 4: what the normaliser removes, what it keeps and that it is stable."""

import pytest

from text_moderation.normalise_text import normalise_text

CASES = [
    pytest.param("ha\u200bte", "hate", id="a zero-width space inside a word"),
    pytest.param("ha‍te", "hate", id="a zero-width joiner inside a word"),
    pytest.param("﻿hello", "hello", id="a byte order mark at the start"),
    pytest.param("so­ft", "soft", id="a soft hyphen"),
    pytest.param("be\x00ll\x07", "bell", id="control characters"),
    pytest.param("ｈｅｌｌｏ", "hello", id="full-width letters"),
    pytest.param("ﬁne", "fine", id="a ligature"),
    pytest.param("a \t\r\n  b", "a b", id="a run of mixed whitespace"),
    # NFKC run before the removal would leave the accent apart from its letter.
    pytest.param(
        "cafe\u200b\u0301", "caf\u00e9", id="an accent after a zero-width space"
    ),
    pytest.param("a  b", "a b", id="a no-break space and an em space"),
    pytest.param("  padded\n", "padded", id="whitespace at the ends"),
    pytest.param(" \u200b\t\n", "", id="nothing but whitespace and invisibles"),
    pytest.param("a\x1fb", "a b", id="a control character that is whitespace"),
]


@pytest.mark.parametrize(("written", "scored"), CASES)
def test_the_normaliser_gives_the_scored_text(written: str, scored: str) -> None:
    assert normalise_text(written) == scored


@pytest.mark.parametrize(("written", "scored"), CASES)
def test_normalising_twice_gives_the_same_text(written: str, scored: str) -> None:
    assert normalise_text(normalise_text(written)) == scored


def test_the_normaliser_keeps_case() -> None:
    assert normalise_text("Stop SHOUTING") == "Stop SHOUTING"


def test_the_normaliser_does_not_map_look_alike_letters() -> None:
    cyrillic_a = "а"
    assert normalise_text(f"h{cyrillic_a}te") == f"h{cyrillic_a}te"
