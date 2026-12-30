"""Cleaning of text the parent types: player labels, character names and every play text field.

One rule for all of them, so a name and a scene title cannot be cleaned differently:

* control characters (Unicode category ``Cc``, for example NUL, ESC, DEL) are removed, except
  whitespace, which counts as a word break;
* bidirectional controls (embeddings, overrides, isolates and the directional marks) are removed,
  so a name cannot reorder the text shown after it;
* invisible characters with no job in spelling (zero-width space, word joiner, byte order mark,
  soft hyphen, Hangul filler) are removed, so two labels cannot look alike while differing
  invisibly. The zero-width non-joiner and joiner are kept: Persian and Indic spelling and emoji
  sequences need them;
* runs of whitespace collapse to one space and the ends are trimmed.

Text with no visible character after cleaning counts as empty. A character is visible only if
both hold:

1. its Unicode general category is a letter, number, punctuation or symbol (``L*``, ``N*``,
   ``P*``, ``S*``). Marks (``M*``: combining marks, variation selectors, the combining grapheme
   joiner, the Khmer inherent vowels), separators (``Z*``) and "other" (``C*``: control, format
   such as the joiners and tag characters, surrogate, private use, unassigned) never count on
   their own; a mark needs a visible base character in the same field;
2. it is not in :data:`BLANK_RENDERING`, the letters and symbols that render as blank space (the
   Hangul fillers, the braille pattern blank, the Khitan small script filler).

So a field of only joiners, variation selectors or combining marks is empty, while a word with a
joiner between its letters or a mark on a letter is kept unchanged. Empty text is refused (422
``invalid_name``) unless the caller allows it, in which case it is returned as ``""``, the same as
a blank field.

Accepted limit: categories come from the running Python's Unicode data, so a name made only of
code points unassigned there (for example an emoji newer than that data) is refused.
"""

from __future__ import annotations

import unicodedata
from typing import Final

from dnd.core.errors import InvalidNameError

# LRM, RLM, ALM; LRE, RLE, PDF, LRO, RLO; LRI, RLI, FSI, PDI.
BIDI_CONTROLS: Final = frozenset(
    "\u200e\u200f\u061c\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)
# ZWSP, WJ, BOM (zero-width no-break space), soft hyphen, Hangul filler. Not ZWNJ (U+200C) or
# ZWJ (U+200D): they shape real words and emoji.
ZERO_WIDTH: Final = frozenset("\u200b\u2060\ufeff\u00ad\u3164")
# Letters and symbols that render as blank space, so they never count as visible: Hangul
# choseong and jungseong fillers, Hangul filler, halfwidth Hangul filler, braille pattern blank,
# Khitan small script filler.
BLANK_RENDERING: Final = frozenset("\u115f\u1160\u3164\uffa0\u2800\U00016fe4")
# General category initials that can be visible: letters, numbers, punctuation, symbols.
_VISIBLE_CATEGORIES: Final = frozenset("LNPS")


def _keep(ch: str) -> str:
    if ch.isspace():
        return " "
    if ch in BIDI_CONTROLS or ch in ZERO_WIDTH or unicodedata.category(ch) == "Cc":
        return ""
    return ch


def strip_controls(value: str) -> str:
    """``value`` without control, bidirectional-control or invisible filler characters,
    whitespace collapsed."""
    return " ".join("".join(_keep(ch) for ch in value).split())


def has_visible(value: str) -> bool:
    """Whether ``value`` holds a letter, number, punctuation or symbol that is not in
    :data:`BLANK_RENDERING`; marks, separators and other characters never count."""
    return any(
        unicodedata.category(ch)[0] in _VISIBLE_CATEGORIES and ch not in BLANK_RENDERING
        for ch in value
    )


def clean_text(value: str, what: str, *, allow_empty: bool = False) -> str:
    """:func:`strip_controls`; text with no visible character is empty: refused (422
    ``invalid_name``) unless allowed, then returned as ``""``."""
    cleaned = strip_controls(value)
    if has_visible(cleaned):
        return cleaned
    if not allow_empty:
        raise InvalidNameError(f"{what} must not be empty")
    return ""


__all__ = [
    "BIDI_CONTROLS",
    "BLANK_RENDERING",
    "ZERO_WIDTH",
    "clean_text",
    "has_visible",
    "strip_controls",
]
