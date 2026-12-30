"""From a finding to a draft test: the conversation up to the failure, and what must not happen again."""

from __future__ import annotations

from collections.abc import Iterable

from voiceregress.schema.calls import AudioRef, CallRecord, Event, NoteEvent, ToolCallEvent, ToolResultEvent, TurnEvent
from voiceregress.schema.cases import (
    ArgumentSaidCheck,
    AudioClip,
    Expectation,
    HeardCheck,
    HeardNumberCheck,
    Note,
    Origin,
    Span,
    Step,
    TestCase,
    ToolCall,
    ToolResult,
    Turn,
)
from voiceregress.schema.contracts import Finding, Observation, Rule


class DraftError(ValueError):
    """This finding cannot become a test; the message says why."""


def _caller(event: Event) -> bool:
    return isinstance(event, TurnEvent) and event.speaker == "caller"


def _step(event: Event) -> Step:
    if isinstance(event, TurnEvent):
        return Turn(speaker=event.speaker, text=event.text, signature=event.signature)
    if isinstance(event, ToolCallEvent):
        return ToolCall(id=event.id, name=event.name, arguments=event.arguments, signature=event.signature)
    if isinstance(event, NoteEvent):
        return Note(role=event.role, text=event.text)
    return ToolResult(call_id=event.call_id, ok=event.ok, content=event.content, raised=event.raised)


def _response_start(call: CallRecord, event_seq: int) -> int:
    """Where the agent's response holding this event begins: right after the caller's last line before it."""
    at = next((i for i, e in enumerate(call.events) if e.seq == event_seq), None)
    if at is None:
        raise DraftError(f"call {call.call_id} has no event {event_seq}")
    start = next((i for i in range(at, 0, -1) if _caller(call.events[i - 1])), None)
    if start is None:
        raise DraftError("the caller had not spoken before the failure, so there is no line to replay")
    return start


def _step_start(call: CallRecord, event_seq: int) -> tuple[int, int]:
    """Where the response holding this event begins, and where its step does: after the last tool result, or note of
    the agent's code, before it (the model answered that)."""
    start = _response_start(call, event_seq)
    at = next(i for i, e in enumerate(call.events) if e.seq == event_seq)
    results = [i for i in range(start, at) if isinstance(call.events[i], ToolResultEvent | NoteEvent)]
    return start, (results[-1] + 1 if results else start)


def _reply_end(call: CallRecord, start: int) -> int:
    """Where the reply that begins at ``start`` ends: at the caller's next line."""
    return next((i for i in range(start, len(call.events)) if _caller(call.events[i])), len(call.events))


def _by_response(call: CallRecord, start: int, event_seq: int) -> tuple[list[Event], list[Event]] | None:
    """When every step of the agent in the reply says which of the model's responses it came from (a Pipecat
    recording's order is not the model's): the steps before the event's response, with the results the model had read
    by then, in the record's order (what the model saw), and the event's own response. Else None."""
    reply = call.events[start : _reply_end(call, start)]
    steps = [e for e in reply if isinstance(e, TurnEvent | ToolCallEvent)]
    if not steps or any(e.response is None for e in steps):
        return None
    failing = next((e for e in reply if e.seq == event_seq), None)
    if not isinstance(failing, TurnEvent | ToolCallEvent) or failing.response is None:
        return None
    mine = failing.response
    done: list[Event] = []
    # each earlier response as the model gave it: its words, its calls, then the results it read (Pipecat's context
    # keeps a response's words after its results)
    for response in sorted({e.response for e in steps if e.response is not None and e.response < mine}):
        calls = [e for e in steps if isinstance(e, ToolCallEvent) and e.response == response]
        ids = {c.id for c in calls}
        done += [e for e in steps if isinstance(e, TurnEvent) and e.response == response] + calls
        done += [e for e in reply if isinstance(e, ToolResultEvent) and e.call_id in ids]
        done += [
            e
            for e in reply
            if isinstance(e, NoteEvent)
            and _before_response(reply, e, response + 1)
            and not _before_response(reply, e, response)
        ]
    own: list[Event] = [e for e in steps if e.response == mine]
    return done, own


def _before_response(reply: list[Event], note: NoteEvent, response: int) -> bool:
    """A note of the agent's code before the first step of ``response``: the model read it."""
    first = next(
        (i for i, e in enumerate(reply) if isinstance(e, TurnEvent | ToolCallEvent) and e.response == response), None
    )
    return first is not None and reply.index(note) < first


def _test_id(call: CallRecord, finding: Finding) -> str:
    about = getattr(finding.expectation, "argument", None)  # one tool call can have two findings
    return "-".join([call.call_id, str(finding.event_seq), finding.rule, *([about] if about else [])]).replace("_", "-")


def draft(call: CallRecord, finding: Finding) -> TestCase:
    start, step = _step_start(call, finding.event_seq)
    done = call.events[start:step]  # the agent's steps in this reply before the failing one, replayed as recorded
    numbered = _by_response(call, start, finding.event_seq)
    if numbered is not None:  # the model's own responses, not the record's order (Milestone 28)
        done = numbered[0]
        if done and not isinstance(done[-1], ToolResultEvent | NoteEvent):
            raise DraftError(
                "the response before the failing one ended with the agent's words, with no tool's result or a note "
                "after them: that step cannot be replayed"
            )
    answered = {e.call_id for e in done if isinstance(e, ToolResultEvent)}
    open_calls = {e.id: e.name for e in call.events[:start] if isinstance(e, ToolCallEvent)}
    if late := [open_calls[c] for c in answered if c in open_calls]:
        raise DraftError(
            f"the result of {', '.join(late)} came after the caller had spoken; that cannot be replayed yet"
        )
    # On a record that may not keep a reply's own steps in order (Pipecat), only a note is a sure boundary: the
    # agent's code adds it between two replies, so the step after it is a whole reply (ADR-10).
    if done and numbered is None and call.steps_in_order is False and not isinstance(done[-1], NoteEvent):
        raise DraftError(
            "the failure came after a tool's result, and this recording does not keep the order of the agent's steps "
            "within a reply, so the step cannot be replayed"
        )
    results = [e.call_id for e in done if isinstance(e, ToolResultEvent)]
    if twice := sorted({c for c in results if results.count(c) > 1}):
        raise DraftError(
            f"the tool call {', '.join(twice)} has two results in the record; that step cannot be replayed"
        )
    if waiting := [e.name for e in done if isinstance(e, ToolCallEvent) and e.id not in answered]:
        raise DraftError(f"{', '.join(waiting)} had no result yet when the agent went on; that step cannot be replayed")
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
        already_done=[_step(e) for e in done] or None,
    )


def recorded_steps(call: CallRecord, event_seq: int) -> list[Step] | None:
    """What a test of this event holds as ``already_done``: the agent's steps in its reply before the failing one."""
    start, step = _step_start(call, event_seq)
    if (numbered := _by_response(call, start, event_seq)) is not None:
        return [_step(e) for e in numbered[0]] or None
    return [_step(e) for e in call.events[start:step]] or None


def recorded_response(call: CallRecord, event_seq: int) -> Observation:
    """What the agent did in this event's step on the call itself: from the caller's last line, or the last tool result
    or note of its code before the event, to the next tool result, note or caller line.

    A replay sees exactly this much, so a test that only fails on something later would never fail again."""
    start, step = _step_start(call, event_seq)
    if (numbered := _by_response(call, start, event_seq)) is not None:
        own = numbered[1]
        said = " ".join(e.text for e in own if isinstance(e, TurnEvent))
        tools = tuple(
            ToolCall(id=e.id, name=e.name, arguments=e.arguments) for e in own if isinstance(e, ToolCallEvent)
        )
        return Observation(said=said, tool_calls=tools)
    return _response_from(call, step)


def answer_to(call: CallRecord, event_seq: int) -> Observation:
    """The agent's first step after this caller line, on the call. Refused when the caller spoke again first (the
    agent then answered both lines, and a replay of this one alone would not be the same question), when a note of
    the agent's code came first (a replay would not have it), and when the agent did not answer."""
    at = _caller_line(call, event_seq)
    after = call.events[at + 1] if at + 1 < len(call.events) else None
    if after is not None and _caller(after):
        raise DraftError(
            f"the caller went on (event {after.seq}) before the agent answered event {event_seq}: "
            "use the caller's last line before the agent's reply"
        )
    if isinstance(after, NoteEvent):
        raise DraftError(
            f"the agent's code added a note (event {after.seq}) before the model answered event {event_seq}; "
            "a replay of what was heard would not have it"
        )
    answer = _response_from(call, at + 1)
    if not answer.said.strip() and not answer.tool_calls:
        raise DraftError(f"the agent did not answer event {event_seq} on the call")
    return answer


def as_said(call: CallRecord, event_seq: int, said: str) -> CallRecord:
    """The call with this caller line as the caller really said it, for the rules: on the call itself an agent that
    did what it misheard looks right."""
    at = _caller_line(call, event_seq)
    line = call.events[at]
    assert isinstance(line, TurnEvent)
    events = [*call.events[:at], line.model_copy(update={"text": said.strip()}), *call.events[at + 1 :]]
    return call.model_copy(update={"events": events})


def follow_findings(call: CallRecord, event_seq: int, said: str, rules: Iterable[Rule]) -> list[Finding]:
    """What ``draft-audio --then`` follows. A number the agent used is judged against the line as the caller said it:
    on the call, an agent that did what it misheard looks right. Every other rule judges the call as it went: asking
    again after a mishearing is what the agent should do, not a problem."""
    corrected = as_said(call, event_seq, said)
    found: list[Finding] = []
    for rule in rules:
        found += [f for f in rule.check(call) if not isinstance(f.expectation, ArgumentSaidCheck)]
        found += [f for f in rule.check(corrected) if isinstance(f.expectation, ArgumentSaidCheck)]
    return found


def _first_step_after(call: CallRecord, event_seq: int, at: int) -> bool:
    """Whether this event is in the agent's first step after the caller line at ``at``."""
    try:
        return _step_start(call, event_seq) == (at + 1, at + 1)
    except DraftError:
        return False


def _response_from(call: CallRecord, start: int) -> Observation:
    said: list[str] = []
    tools: list[ToolCall] = []
    for event in call.events[start:]:
        if _caller(event) or isinstance(event, ToolResultEvent | NoteEvent):
            break
        if isinstance(event, TurnEvent):
            said.append(event.text)
        elif isinstance(event, ToolCallEvent):
            tools.append(ToolCall(id=event.id, name=event.name, arguments=event.arguments))
    return Observation(said=" ".join(said), tool_calls=tuple(tools))


def _caller_line(call: CallRecord, event_seq: int) -> int:
    at = next((i for i, e in enumerate(call.events) if e.seq == event_seq), None)
    if at is None or not _caller(call.events[at]):
        raise DraftError(f"event {event_seq} of call {call.call_id} is not a caller line")
    return at


def caller_audio(call: CallRecord) -> AudioRef:
    ref = next((a for a in call.audio if a.channel == "caller"), None)
    if ref is None:
        raise DraftError(f"call {call.call_id} has no caller audio: name the file with --audio")
    return ref


def clip_bounds(
    call: CallRecord, event_seq: int, *, from_ms: int | None = None, to_ms: int | None = None
) -> tuple[int, int]:
    """Where in the call the caller's line is: from the event before it to the moment it was heard."""
    at = _caller_line(call, event_seq)
    start = call.events[at - 1].offset_ms if at > 0 else 0
    end = call.events[at].offset_ms
    return (start if from_ms is None else from_ms), (end if to_ms is None else to_ms)


def audio_test_id(call: CallRecord, event_seq: int, then: bool = False, over_agent: bool = False) -> str:
    return f"{call.call_id}-{event_seq}-{'then' if then else 'over-agent' if over_agent else 'heard'}"


LEAD_MS, TAIL_MS = 300, 500  # before the first speech, so the session is listening; after the line, to end the turn
UNTIMED_SPEECH_MS = 60_000  # the agent's first turn has no times: taken as long before the clip


def _spoken(event: Event) -> tuple[int, int] | None:
    """An agent turn's speaking times, when it has them and spoke for some time."""
    if not isinstance(event, TurnEvent) or event.speaker != "agent":
        return None
    if event.spoke_from_ms is None or event.spoke_to_ms is None or event.spoke_to_ms <= event.spoke_from_ms:
        return None
    return event.spoke_from_ms, event.spoke_to_ms


def barge_in_window(call: CallRecord, event_seq: int) -> tuple[int, int, list[Span], int | None]:
    """Where a barge-in test's clip runs in the call, when the agent spoke in it (ms from the clip's start), and
    whether the agent had spoken before it: the clip runs from just before the agent's turns that overlap the line, or
    the line, to just after the line (ADR-12)."""
    at = _caller_line(call, event_seq)
    line = call.events[at]
    assert isinstance(line, TurnEvent)
    if line.spoke_from_ms is None or line.spoke_to_ms is None:
        raise DraftError(
            f"event {event_seq} has no speaking times: a barge-in test needs a LiveKit recording imported by "
            "voiceregress 0.16 or later"
        )
    timed = [(n, times) for n, e in enumerate(call.events) if (times := _spoken(e)) is not None]
    over = [t for _, t in timed if t[0] < line.spoke_to_ms and t[1] > line.spoke_from_ms]
    if not over:
        raise DraftError(f"the agent was not speaking during event {event_seq}: an audio test is enough")
    start = max(0, min(line.spoke_from_ms, *(t[0] for t in over)) - LEAD_MS)
    end = line.spoke_to_ms + TAIL_MS
    inside = [(n, t) for n, t in timed if t[0] < end and t[1] > start]  # also the agent's speech in the lead and tail
    merged: list[list[int]] = []  # recorded turns that overlap are one span
    for a, b in sorted((max(0, a - start), min(end, b) - start) for _, (a, b) in inside):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    spans = [Span(from_ms=a, to_ms=b) for a, b in merged]
    before = None  # how long before the clip the agent first spoke: LiveKit's warm-up clock runs from then
    first = next((e for e in call.events if isinstance(e, TurnEvent) and e.speaker == "agent"), None)
    if first is not None and call.events.index(first) < at:
        if first.spoke_from_ms is None:
            before = UNTIMED_SPEECH_MS
        elif first.spoke_from_ms < start:
            before = start - first.spoke_from_ms
    return start, end, spans, before


def draft_audio(
    call: CallRecord,
    event_seq: int,
    *,
    said: str,
    heard: str | None,
    number: int | None,
    clip: AudioClip,
    then: list[Finding] | None = None,
    over_agent: bool = False,
) -> TestCase:
    """An audio test from a caller line: ``said`` is what the person heard in the clip, by ear. With ``then``, the
    findings of the rules on the call with that line as said (``as_said``), an audio_then_agent test: what was heard
    goes on to the agent, and the problems in its first step after the line are its checks (ADR-11)."""
    at = _caller_line(call, event_seq)
    expect: list[Expectation] = []
    if heard:
        try:
            expect.append(HeardCheck(pattern=heard))
        except ValueError as exc:  # pydantic's ValidationError: the pattern does not compile, or matches anything
            errors = getattr(exc, "errors", None)
            reason = errors()[0]["msg"] if callable(errors) else str(exc)
            raise DraftError(f"the --heard pattern {heard!r} cannot be used: {reason}") from None
    if number is not None:
        expect.append(HeardNumberCheck(number=number))
    if not expect and then is None:
        raise DraftError("say what must be heard: --heard <pattern>, --number <n>, or both")
    if not said.strip():
        raise DraftError("say what the caller really said (--said), as you hear it in the clip")
    if then is not None:
        results = {e.call_id for e in call.events[:at] if isinstance(e, ToolResultEvent)}
        later = {e.call_id for e in call.events[at:] if isinstance(e, ToolResultEvent)}
        open_calls = [e for e in call.events[:at] if isinstance(e, ToolCallEvent) and e.id not in results]
        if late := [e.name for e in open_calls if e.id in later]:
            raise DraftError(
                f"the result of {', '.join(late)} came after the caller had spoken; that cannot be replayed yet"
            )
        answer_to(call, event_seq)  # the agent answered this line alone
        mine = [f for f in then if _first_step_after(call, f.event_seq, at)]
        if not mine:
            raise DraftError(
                f"no rule finds a problem in the agent's first step after event {event_seq}, with the line as the "
                "caller said it (--said)"
            )
        checks: dict[str, Expectation] = {}  # each problem once
        for f in mine:
            checks.setdefault(f.expectation.model_dump_json(), f.expectation)
        return TestCase(
            schema_version=1,
            test_id=audio_test_id(call, event_seq, then=True),
            description="; ".join(dict.fromkeys(f.message for f in mine)),
            mode="audio_then_agent",
            origin=Origin(call_id=call.call_id, rule=mine[0].rule, event_seq=event_seq),
            started_at=call.started_at,
            agent_inputs=call.agent_inputs,
            history=[_step(e) for e in call.events[:at]],
            caller_lines=[said.strip()],
            expect=[*expect, *checks.values()],
            clip=clip,
        )
    if over_agent:
        if call.source.framework != "livekit":
            raise DraftError(
                f"barge-in tests replay into a LiveKit session; this call was recorded on {call.source.framework}"
            )
        _, _, spans, before = barge_in_window(call, event_seq)
        return TestCase(
            schema_version=1,
            test_id=audio_test_id(call, event_seq, over_agent=True),
            mode="barge_in",
            origin=Origin(call_id=call.call_id, rule="heard", event_seq=event_seq),
            started_at=call.started_at,
            agent_inputs=call.agent_inputs,
            caller_lines=[said.strip()],
            expect=expect,
            clip=clip,
            agent_speech=spans,
            agent_first_spoke_before_ms=before,
        )
    return TestCase(
        schema_version=1,
        test_id=audio_test_id(call, event_seq),
        mode="audio",
        origin=Origin(call_id=call.call_id, rule="heard", event_seq=event_seq),
        started_at=call.started_at,
        agent_inputs=call.agent_inputs,
        caller_lines=[said.strip()],
        expect=expect,
        clip=clip,
    )
