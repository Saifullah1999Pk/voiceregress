"""From a finding to a draft test: the conversation up to the failure, and what must not happen again."""

from __future__ import annotations

from voiceregress.schema.calls import CallRecord, Event, ToolCallEvent, ToolResultEvent, TurnEvent
from voiceregress.schema.cases import Origin, Step, TestCase, ToolCall, ToolResult, Turn
from voiceregress.schema.contracts import Finding, Observation


class DraftError(ValueError):
    """This finding cannot become a test; the message says why."""


def _caller(event: Event) -> bool:
    return isinstance(event, TurnEvent) and event.speaker == "caller"


def _step(event: Event) -> Step:
    if isinstance(event, TurnEvent):
        return Turn(speaker=event.speaker, text=event.text)
    if isinstance(event, ToolCallEvent):
        return ToolCall(id=event.id, name=event.name, arguments=event.arguments)
    return ToolResult(call_id=event.call_id, ok=event.ok, content=event.content)


def _response_start(call: CallRecord, event_seq: int) -> int:
    """Where the agent's response holding this event begins: right after the caller's last line before it."""
    at = next((i for i, e in enumerate(call.events) if e.seq == event_seq), None)
    if at is None:
        raise DraftError(f"call {call.call_id} has no event {event_seq}")
    start = next((i for i in range(at, 0, -1) if _caller(call.events[i - 1])), None)
    if start is None:
        raise DraftError("the caller had not spoken before the failure, so there is no line to replay")
    return start


def _test_id(call: CallRecord, finding: Finding) -> str:
    about = getattr(finding.expectation, "argument", None)  # one tool call can have two findings
    return "-".join([call.call_id, str(finding.event_seq), finding.rule, *([about] if about else [])]).replace("_", "-")


def draft(call: CallRecord, finding: Finding) -> TestCase:
    start = _response_start(call, finding.event_seq)
    # A replay sees the first step of a response. A call made after a tool's result came back is a later step.
    done = {e.call_id for e in call.events[start:] if isinstance(e, ToolResultEvent) and e.seq < finding.event_seq}
    if earlier := [e.name for e in call.events[start:] if isinstance(e, ToolCallEvent) and e.id in done]:
        raise DraftError(
            f"the agent had already used {', '.join(earlier)} since the caller's last line; "
            "replaying a later step of a reply is not supported yet"
        )
    open_calls = {e.id: e.name for e in call.events[:start] if isinstance(e, ToolCallEvent)}
    late = [open_calls[c] for c in done if c in open_calls]
    if late:
        raise DraftError(
            f"the result of {', '.join(late)} came after the caller had spoken; that cannot be replayed yet"
        )
    first = start
    while first > 0 and _caller(call.events[first - 1]):
        first -= 1
    return TestCase(
        schema_version=1,
        test_id=_test_id(call, finding),
        description=finding.message,
        mode="transcript",
        origin=Origin(call_id=call.call_id, rule=finding.rule, event_seq=finding.event_seq),
        started_at=call.started_at,
        agent_inputs=call.agent_inputs,
        history=[_step(e) for e in call.events[:first]],
        caller_lines=[e.text for e in call.events[first:start] if isinstance(e, TurnEvent)],
        expect=[finding.expectation],
    )


def recorded_response(call: CallRecord, event_seq: int) -> Observation:
    """What the agent did first on the call itself: from the caller's last line to a tool's result or the next line.

    A replay sees exactly this much, so a test that only fails on something later would never fail again."""
    said: list[str] = []
    tools: list[ToolCall] = []
    for event in call.events[_response_start(call, event_seq) :]:
        if _caller(event) or isinstance(event, ToolResultEvent):
            break
        if isinstance(event, TurnEvent):
            said.append(event.text)
        elif isinstance(event, ToolCallEvent):
            tools.append(ToolCall(id=event.id, name=event.name, arguments=event.arguments))
    return Observation(said=" ".join(said), tool_calls=tuple(tools))
