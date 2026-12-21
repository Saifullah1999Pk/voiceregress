"""Looking for a project's phrases in a spoken line."""

from __future__ import annotations

import re

_STRAIGHT = str.maketrans("’‘“”", "''\"\"")


_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")


def found(pattern: str, text: str) -> str | None:
    """The words that match, or None. Capitals, line breaks and curly quotes make no difference.

    Each sentence is searched on its own: a rule reads one recorded line at a time and a replay gets one stream of
    text, so sentences are what both have in common."""
    straight = pattern.translate(_STRAIGHT)
    for sentence in _SENTENCE_END.split(" ".join(text.translate(_STRAIGHT).split())):
        if match := re.search(straight, sentence, re.IGNORECASE):
            return match[0]
    return None


def says(pattern: str, text: str) -> bool:
    return found(pattern, text) is not None
