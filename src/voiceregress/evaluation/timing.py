"""How long the agent took to answer, and where it was cut off, from the turns' speaking times (Milestone 25).

Plain code over the record: the same call always gives the same times. A time the record lacks is never guessed."""

from __future__ import annotations

from dataclasses import dataclass

from voiceregress.schema.calls import CallRecord, NoteEvent, ToolCallEvent, ToolResultEvent, TurnEvent


@dataclass(frozen=True)
class Reply:
    """An agent turn ``after_ms`` after the caller stopped speaking; below 0 it began while the caller still spoke."""

    event_seq: int
    after_ms: int


@dataclass(frozen=True)
class CutOff:
    """An agent turn the caller cut into ``into_ms`` after it began; None when the record does not say."""

    event_seq: int
    into_ms: int | None


def replies(call: CallRecord) -> list[Reply]:
    """Agent turns right after a caller turn, tool calls and their results between them allowed. A note of the
    agent's code between them means something else prompted the turn, so it is not measured."""
    found: list[Reply] = []
    before: TurnEvent | NoteEvent | None = None
    for event in call.events:
        if isinstance(event, ToolCallEvent | ToolResultEvent):
            continue
        if isinstance(event, TurnEvent) and event.speaker == "agent" and isinstance(before, TurnEvent):
            caller = before if before.speaker == "caller" else None
            if caller is not None and caller.spoke_to_ms is not None and event.spoke_from_ms is not None:
                found.append(Reply(event.seq, event.spoke_from_ms - caller.spoke_to_ms))
        before = event
    return found


def cut_offs(call: CallRecord) -> list[CutOff]:
    """Interrupted agent turns. The caller's next turn cut in when it began while the agent was speaking."""
    turns = [e for e in call.events if isinstance(e, TurnEvent)]
    found: list[CutOff] = []
    for n, turn in enumerate(turns):
        if turn.speaker != "agent" or not turn.interrupted:
            continue
        nxt = turns[n + 1] if n + 1 < len(turns) else None
        began = turn.spoke_from_ms
        cut = nxt.spoke_from_ms if nxt is not None and nxt.speaker == "caller" else None
        into = None
        if (
            began is not None
            and cut is not None
            and cut >= began
            and (turn.spoke_to_ms is None or cut <= turn.spoke_to_ms)
        ):
            into = cut - began
        found.append(CutOff(turn.seq, into))
    return found
