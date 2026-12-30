import json
from pathlib import Path
from typing import Any

import pytest

from voiceregress.schema.base import SchemaError, parse, unknown_fields
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase, Turn, content_hash, replay_steps
from voiceregress.schema.export import json_schemas

CASE: dict[str, Any] = {
    "schema_version": 1,
    "test_id": "t",
    "mode": "transcript",
    "origin": {"call_id": "call-1", "rule": "argument_said", "event_seq": 6},
    "started_at": "2026-12-18T15:44:24+05:00",
    "history": [{"type": "turn", "speaker": "agent", "text": "Hi"}],
    "caller_lines": ["It’s 1,750 rupees."],
    "expect": [{"check": "argument_said", "tool": "confirm", "argument": "minutes", "unit": "minutes"}],
}


def test_a_call_survives_a_save_and_reload(call_data):
    call = parse(CallRecord, call_data)
    assert parse(CallRecord, json.loads(call.model_dump_json())) == call
    assert call.gaps == ["cut-off tool calls are not recorded"]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda d: d.update(started_at="2026-12-18T15:44:24"), "started_at"),
        (lambda d: d["events"][3].update(seq=2), "events.3.seq"),
        (lambda d: d["events"][3].update(seq=3), "events.3.seq"),  # repeated, not only going back
        (lambda d: d.update(schema_version=2), "schema_version"),
        (lambda d: d.pop("schema_version"), "schema_version"),
        (lambda d: d.update(call_id="../x"), "call_id"),
        (lambda d: d["events"][2].update(call_id="nope"), "events.2.call_id"),
        (lambda d: d["events"][5].update(id="t1"), "events.5.id"),
        (lambda d: d["events"][0].update(type="noise"), "events.0"),
    ],
)
def test_a_bad_record_is_refused_and_the_field_is_named(call_data, change, field):
    change(call_data)
    with pytest.raises(SchemaError) as caught:
        parse(CallRecord, call_data)
    assert field in str(caught.value)


def test_unknown_fields_are_kept_and_listed(call_data):
    call_data["mood"] = "good"
    call_data["events"][0]["loudness"] = 3
    call = parse(CallRecord, call_data)
    assert unknown_fields(call) == ["mood", "events.0.loudness"]
    assert json.loads(call.model_dump_json())["events"][0]["loudness"] == 3


def test_a_case_survives_a_save_and_reload():
    case = parse(TestCase, CASE)
    assert parse(TestCase, json.loads(case.model_dump_json())) == case


def test_a_case_needs_a_caller_line_and_an_expectation():
    for field in ("caller_lines", "expect"):
        with pytest.raises(SchemaError, match=field):
            parse(TestCase, {**CASE, field: []})


def test_the_hash_covers_everything_but_the_approval():
    case = parse(TestCase, CASE)
    approved = parse(TestCase, {**CASE, "approval": {"by": "A", "at": "2026-12-21T10:00:00Z", "content_hash": "x"}})
    assert content_hash(approved) == content_hash(case)
    assert content_hash(parse(TestCase, {**CASE, "caller_lines": ["It’s 1,750 rupee."]})) != content_hash(case)
    assert content_hash(parse(TestCase, {**CASE, "note": "x"})) != content_hash(case)


def test_the_hash_does_not_depend_on_fields_left_out():
    """A field added later defaults to None; it must not cancel approvals given before it existed."""
    explicit = {**CASE, "description": None, "expect": [{**CASE["expect"][0]}]}
    assert content_hash(parse(TestCase, explicit)) == content_hash(parse(TestCase, CASE))
    assert "description" not in parse(TestCase, CASE).model_dump(exclude_none=True)
    assert content_hash(parse(TestCase, CASE)) == "20d5ab23ad0faf4b174bd6d2bf5c4b7b783634beb35aaa5c3442dc7311ead674"


def test_the_published_json_schemas_are_current():
    folder = Path(__file__).parent.parent / "schemas"
    for name, schema in json_schemas().items():
        assert json.loads((folder / name).read_text(encoding="utf-8")) == schema, (
            f"run: python -m voiceregress.schema.export ({name})"
        )


AUDIO: dict[str, Any] = {
    "schema_version": 1,
    "test_id": "a",
    "mode": "audio",
    "origin": {"call_id": "call-1", "rule": "heard", "event_seq": 4},
    "started_at": "2026-12-18T15:44:24+05:00",
    "clip": {"file": "clips/a.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 19100, "to_ms": 28900},
    "caller_lines": ["We have chicken karahi for 1450."],
    "expect": [{"check": "heard", "pattern": "karahi"}, {"check": "heard_number", "number": 1450}],
}


def test_an_audio_case_survives_a_save_and_reload():
    case = parse(TestCase, AUDIO)
    assert parse(TestCase, json.loads(case.model_dump_json())) == case
    assert case.clip is not None and case.clip.to_ms == 28900


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("clip"), "clip"),
        (lambda d: d.update(expect=[{"check": "not_said", "pattern": "as an ai"}]), "not_said"),
        (lambda d: d["clip"].update(to_ms=19100), "to_ms"),
        (lambda d: d["clip"].update(file="../a.wav"), "file"),
        (lambda d: d["clip"].update(file="C:/a.wav"), "file"),
    ],
)
def test_a_bad_audio_case_is_refused(change, message):
    data = json.loads(json.dumps(AUDIO))
    change(data)
    with pytest.raises(SchemaError, match=message):
        parse(TestCase, data)


def test_a_transcript_case_takes_no_clip_and_no_hearing_checks():
    with pytest.raises(SchemaError, match="clip"):
        parse(TestCase, {**CASE, "clip": AUDIO["clip"]})
    with pytest.raises(SchemaError, match="heard"):
        parse(TestCase, {**CASE, "expect": [{"check": "heard", "pattern": "karahi"}]})


def test_a_changed_clip_cancels_the_approval():
    other = json.loads(json.dumps(AUDIO))
    other["clip"]["sha256"] = "cd" * 32
    assert content_hash(parse(TestCase, other)) != content_hash(parse(TestCase, AUDIO))


def test_an_approval_says_whether_the_clip_was_heard():
    approval = {"by": "A", "at": "2026-12-22T10:00:00Z", "content_hash": "x", "listened": True}
    case = parse(TestCase, {**AUDIO, "approval": approval})
    assert case.approval is not None and case.approval.listened is True
    assert content_hash(case) == content_hash(parse(TestCase, AUDIO))


def test_a_kind_of_check_this_release_does_not_know_is_refused_by_name():
    """ADR-07: the discriminator names the kind it does not know (as 2e033a4 does for heard, checked in review)."""
    with pytest.raises(SchemaError, match="heard_loudly"):
        parse(TestCase, {**AUDIO, "expect": [{"check": "heard_loudly", "pattern": "x"}]})


# Milestone 6: what the agent had already done in the same reply, before the step a test judges.
DONE: list[dict[str, Any]] = [
    {"type": "turn", "speaker": "agent", "text": "One moment."},
    {"type": "tool_call", "id": "a", "name": "quote", "arguments": {}},
    {"type": "tool_call", "id": "b", "name": "fees", "arguments": {}},
    {"type": "tool_result", "call_id": "b", "ok": True, "content": "fee 150"},
    {"type": "tool_result", "call_id": "a", "ok": True, "content": "total 2600"},
]


def test_a_later_step_case_survives_a_save_and_reload():
    case = parse(TestCase, {**CASE, "already_done": DONE})
    assert parse(TestCase, json.loads(case.model_dump_json())) == case
    assert content_hash(case) != content_hash(parse(TestCase, CASE))


def test_a_case_without_a_later_step_keeps_its_hash():
    assert "already_done" not in parse(TestCase, CASE).model_dump(exclude_none=True)


@pytest.mark.parametrize(
    ("done", "message"),
    [
        ([], "already_done"),
        ([{"type": "turn", "speaker": "caller", "text": "Hello?"}, *DONE], "caller"),
        (DONE[:4], "a: no result"),
        (DONE[:1], "end with a tool's result"),
        ([*DONE, {"type": "turn", "speaker": "agent", "text": "So."}], "end with a tool's result"),
        ([*DONE, {"type": "tool_result", "call_id": "z", "ok": True, "content": "?"}], "z: no call"),
    ],
)
def test_a_bad_later_step_is_refused(done, message):
    with pytest.raises(SchemaError, match=message):
        parse(TestCase, {**CASE, "already_done": done})


def test_an_audio_case_takes_no_later_step():
    with pytest.raises(SchemaError, match="already_done"):
        parse(TestCase, {**AUDIO, "already_done": DONE})


def test_a_replay_feeds_history_then_the_caller_then_what_the_agent_already_did():
    case = parse(TestCase, {**CASE, "caller_lines": ["One.", "Two."], "already_done": DONE})
    steps = replay_steps(case)
    assert steps[:3] == [case.history[0], Turn(speaker="caller", text="One."), Turn(speaker="caller", text="Two.")]
    assert steps[3:] == case.already_done
    assert replay_steps(parse(TestCase, CASE))[-1] == Turn(speaker="caller", text="It’s 1,750 rupees.")


@pytest.mark.parametrize(
    ("done", "message"),
    [
        ([DONE[3], DONE[1], DONE[2], DONE[4]], "b: result before its call"),
        ([*DONE, DONE[4]], "a: two results"),
    ],
)
def test_a_result_must_follow_its_call_once(done, message):
    with pytest.raises(SchemaError, match=message):
        parse(TestCase, {**CASE, "already_done": done})


# Milestone 7: a message the agent's own code added during the call (a nudge, a note).
NOTE = {"type": "note", "role": "developer", "text": "You said nothing. Continue the call."}


def test_a_call_keeps_a_note_in_its_place(call_data):
    call_data["events"].insert(4, {"seq": 0, "offset_ms": 950, **NOTE})
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    assert call.events[4].type == "note" and call.events[4].role == "developer"
    assert parse(CallRecord, json.loads(call.model_dump_json())) == call


def test_a_note_is_the_agents_codes_never_the_callers():
    with pytest.raises(SchemaError, match="role"):
        parse(TestCase, {**CASE, "history": [{**NOTE, "role": "user"}]})


def test_a_test_replays_notes_in_history_and_can_answer_one():
    case = parse(TestCase, {**CASE, "history": [NOTE], "already_done": [*DONE, NOTE]})
    assert [s.type for s in replay_steps(case)] == [
        "note",
        "turn",
        "turn",
        "tool_call",
        "tool_call",
        "tool_result",
        "tool_result",
        "note",
    ]
    parse(TestCase, {**CASE, "already_done": [NOTE]})  # a nudge right after the caller's lines
    with pytest.raises(SchemaError, match="end with a tool's result or a note"):
        parse(TestCase, {**CASE, "already_done": [NOTE, DONE[0]]})


def test_a_kind_of_step_this_release_does_not_know_is_refused_by_name():
    with pytest.raises(SchemaError, match="whisper"):
        parse(TestCase, {**CASE, "history": [{"type": "whisper", "text": "x"}]})


# Gemini 3's thought signature: the model's opaque state for a step, sent back with it (Milestone 7, FR-005).
def test_a_step_keeps_the_models_signature_and_old_tests_their_hash():
    signed = {**CASE, "history": [{"type": "turn", "speaker": "agent", "text": "Hi", "signature": "c2ln"}]}
    case = parse(TestCase, signed)
    assert case.history[0].signature == "c2ln" and unknown_fields(case) == []
    assert content_hash(case) != content_hash(parse(TestCase, CASE))
    assert content_hash(parse(TestCase, CASE)) == "20d5ab23ad0faf4b174bd6d2bf5c4b7b783634beb35aaa5c3442dc7311ead674"


def test_a_recorded_tool_call_keeps_its_signature(call_data):
    call_data["events"][1]["signature"] = "c2ln"
    call = parse(CallRecord, call_data)
    assert call.events[1].signature == "c2ln" and unknown_fields(call) == []


def test_a_signature_that_is_not_base64_is_refused_by_name():
    with pytest.raises(SchemaError, match="signature"):
        parse(
            TestCase,
            {**CASE, "history": [{"type": "turn", "speaker": "agent", "text": "Hi", "signature": "not base64!"}]},
        )


def test_already_done_refuses_two_calls_with_one_id():
    from voiceregress.schema.cases import ToolCall, ToolResult, _check_already_done

    steps = [
        ToolCall(id="a", name="x", arguments={}),
        ToolCall(id="a", name="x", arguments={}),
        ToolResult(call_id="a", ok=True, content=""),
    ]
    with pytest.raises(ValueError, match="two calls"):
        _check_already_done(steps)


def test_a_signature_must_be_strict_base64():
    from pydantic import TypeAdapter, ValidationError

    from voiceregress.schema.base import Signature

    assert TypeAdapter(Signature).validate_python("AnRleHQ=") == "AnRleHQ="
    with pytest.raises(ValidationError, match="not base64"):
        TypeAdapter(Signature).validate_python("An$Rle:HQ=")


# Milestone 24: the clip goes through the recogniser, what it heard to the agent, and the agent's step is judged.
THEN: dict[str, Any] = {
    **AUDIO,
    "test_id": "then",
    "mode": "audio_then_agent",
    "history": [{"type": "turn", "speaker": "agent", "text": "What would you like?"}],
    "caller_lines": ["One chicken tikka, please."],
    "expect": [
        {"check": "heard", "pattern": "tikka"},
        {"check": "tool_called", "tool": "add_item", "arguments": {"item": "chicken tikka"}},
    ],
}


def test_an_audio_then_agent_case_survives_a_save_and_reload():
    case = parse(TestCase, THEN)
    assert parse(TestCase, json.loads(case.model_dump_json())) == case
    assert case.mode == "audio_then_agent" and case.clip is not None
    assert content_hash(case) != content_hash(parse(TestCase, {**THEN, "mode": "audio", "expect": THEN["expect"][:1]}))


def test_an_audio_then_agent_case_needs_no_hearing_check():
    assert parse(TestCase, {**THEN, "expect": THEN["expect"][1:]}).expect[0].check == "tool_called"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("clip"), "needs a clip"),
        (lambda d: d.update(expect=d["expect"][:1]), "a check of what the agent did"),
        (lambda d: d.update(caller_lines=["One.", "Two."]), "one caller line"),
        (lambda d: d.update(already_done=DONE), "already_done"),
    ],
)
def test_a_bad_audio_then_agent_case_is_refused(change, message):
    data = json.loads(json.dumps(THEN))
    change(data)
    with pytest.raises(SchemaError, match=message):
        parse(TestCase, data)


def test_audio_and_transcript_cases_keep_their_rules():
    """Unchanged by Milestone 24: an audio test still takes only hearing checks, a transcript test none."""
    with pytest.raises(SchemaError, match="tool_called does not belong in an audio test"):
        parse(TestCase, {**AUDIO, "expect": THEN["expect"]})
    with pytest.raises(SchemaError, match="heard does not belong in a transcript test"):
        parse(TestCase, {**CASE, "expect": THEN["expect"]})


# Milestone 25: when a turn was spoken.
@pytest.mark.parametrize(
    ("times", "message"),
    [({"spoke_from_ms": -1, "spoke_to_ms": 5}, "spoke_from_ms"), ({"spoke_from_ms": 9, "spoke_to_ms": 5}, "before")],
)
def test_a_turns_speaking_times_are_checked(call_data, times, message):
    call_data["events"][0].update(times)
    with pytest.raises(SchemaError, match=message):
        parse(CallRecord, call_data)


def test_a_turn_keeps_its_speaking_times(call_data):
    call_data["events"][0].update(spoke_from_ms=100, spoke_to_ms=900)
    call = parse(CallRecord, call_data)
    assert (call.events[0].spoke_from_ms, call.events[0].spoke_to_ms) == (100, 900)
    assert parse(CallRecord, json.loads(call.model_dump_json())) == call
