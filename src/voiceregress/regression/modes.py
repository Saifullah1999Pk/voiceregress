"""Which kinds of replay a recorded call allows, and why not the others (ADR-06: not every call can be reproduced)."""

from __future__ import annotations

from typing import Literal

from voiceregress.schema.calls import CallRecord, TurnEvent

Mode = Literal["transcript", "audio"]


def replay_modes(call: CallRecord) -> dict[Mode, str | None]:
    """For each mode: None when the call allows it, otherwise what it is missing."""
    caller = any(isinstance(e, TurnEvent) and e.speaker == "caller" for e in call.events)
    audio = any(a.channel == "caller" for a in call.audio)
    no_lines = None if caller else "no caller lines"
    missing = [why for why in (no_lines, None if audio else "no caller audio") if why]
    return {"transcript": no_lines, "audio": "; ".join(missing) or None}


def describe(modes: dict[Mode, str | None]) -> str:
    return "; ".join(f"{mode} {'yes' if why is None else f'no ({why})'}" for mode, why in modes.items())
