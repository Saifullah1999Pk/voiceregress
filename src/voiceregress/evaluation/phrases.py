"""Looking for a project's phrases in a spoken line."""

from __future__ import annotations

import re

_STRAIGHT = str.maketrans("’‘“”", "''\"\"")


def found(pattern: str, text: str) -> str | None:
    """The words that match, or None. Capitals, line breaks and curly quotes make no difference."""
    match = re.search(pattern, " ".join(text.translate(_STRAIGHT).split()), re.IGNORECASE)
    return match[0] if match else None


def says(pattern: str, text: str) -> bool:
    return found(pattern, text) is not None
