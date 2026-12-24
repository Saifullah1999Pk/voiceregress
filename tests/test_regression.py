import asyncio
from datetime import UTC, datetime

import pytest

from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.approval import ApprovalError, approve, is_approved, verify
from voiceregress.regression.draft import DraftError, draft, recorded_response
from voiceregress.regression.run import exit_code, run_case
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import Approval, TestCase, content_hash
from voiceregress.schema.contracts import CaseResult, Observation

NOW = datetime(2026, 12, 21, 10, tzinfo=UTC)
RULE = ArgumentSaid("confirm", "minutes", "minutes")


@pytest.fixture
def call(call_data):
    return parse(CallRecord, call_data)


@pytest.fixture
def case(call):
    return draft(call, RULE.check(call)[0])


def test_a_draft_holds_the_conversation_up_to_the_failure(call, case):
    assert case.caller_lines == ["Let me see.", "It’s 1,750 rupees."]
    assert [s.type for s in case.history] == ["turn", "tool_call", "tool_result"]
    assert case.origin.call_id == "call-1"
    assert case.origin.event_seq == 6
    assert case.agent_inputs == {"goal": "dinner"}
    assert case.started_at == call.started_at
    assert case.approval is None


def _later_step(call_data, *steps):
    """Steps the agent took after the caller's lines and before the failing confirm (event 6)."""
    call_data["events"][5:5] = [{"seq": 0, **s} for s in steps]
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    return parse(CallRecord, call_data)


LOOK_UP = {"type": "tool_call", "offset_ms": 1100, "id": "t9", "name": "look_up", "arguments": {}}
FOUND = {"type": "tool_result", "offset_ms": 1150, "call_id": "t9", "ok": True, "content": "x"}


def test_a_failure_in_the_first_step_has_nothing_already_done(case):
    assert case.already_done is None


def test_a_failure_in_a_later_step_keeps_what_the_agent_already_did(call_data):
    call = _later_step(
        call_data, {"type": "turn", "offset_ms": 1000, "speaker": "agent", "text": "One moment."}, LOOK_UP, FOUND
    )
    case = draft(call, RULE.check(call)[0])
    assert case.caller_lines == ["Let me see.", "It’s 1,750 rupees."]
    assert [s.type for s in case.history] == ["turn", "tool_call", "tool_result"]
    assert [s.type for s in case.already_done or []] == ["turn", "tool_call", "tool_result"]
    assert verify(call, case)  # it fails on the call's own step after the result


def test_the_recorded_response_of_a_later_step_starts_after_the_last_result(call_data):
    said = {"type": "turn", "offset_ms": 1000, "speaker": "agent", "text": "Forty-five minutes, PKR."}
    call = _later_step(call_data, said, LOOK_UP, FOUND)
    seen = recorded_response(call, 9)
    assert seen.said == ""
    assert [c.name for c in seen.tool_calls] == ["confirm"]


def test_a_later_step_after_parallel_calls_keeps_both(call_data):
    other = {**LOOK_UP, "id": "t8", "name": "fees"}
    call = _later_step(call_data, LOOK_UP, other, {**FOUND, "call_id": "t8"}, FOUND)
    case = draft(call, RULE.check(call)[0])
    assert [s.type for s in case.already_done or []] == ["tool_call", "tool_call", "tool_result", "tool_result"]


def test_a_tool_still_waiting_for_its_result_is_refused(call_data):
    other = {**LOOK_UP, "id": "t8", "name": "fees"}
    call = _later_step(call_data, LOOK_UP, other, FOUND)
    with pytest.raises(DraftError, match="fees"):
        draft(call, RULE.check(call)[0])


def test_a_failure_before_the_caller_spoke_is_refused(call_data):
    finding = RULE.check(parse(CallRecord, call_data))[0]
    call_data["events"] = [call_data["events"][5]]
    with pytest.raises(DraftError, match="caller"):
        draft(parse(CallRecord, call_data), finding)


def test_a_good_draft_fails_on_the_original_call(call, case):
    assert any("45" in reason for reason in verify(call, case))


def test_a_test_that_misses_the_problem_cannot_be_approved(call, case):
    useless = case.model_copy(update={"expect": [case.expect[0].model_copy(update={"argument": "total"})]})
    assert verify(call, useless) == []
    with pytest.raises(ApprovalError, match="original call"):
        approve(call, useless, "Saif", NOW)


def test_a_test_is_verified_against_its_own_call(call, case):
    with pytest.raises(ApprovalError, match="call-1"):
        verify(call.model_copy(update={"call_id": "other"}), case)
    with pytest.raises(ApprovalError, match="99"):
        verify(call, case.model_copy(update={"origin": case.origin.model_copy(update={"event_seq": 99})}))


def test_an_approval_covers_exactly_what_was_approved(call, case):
    approved = approve(call, case, "Saif", NOW)
    assert is_approved(approved)
    assert approved.approval.by == "Saif"
    assert not is_approved(case)
    assert not is_approved(approved.model_copy(update={"caller_lines": ["Let me see", "It’s 1,750 rupees."]}))


class FakeDriver:
    mode = "transcript"

    def __init__(self, *observations, blockers=()):
        self._observations, self._blockers, self.runs = list(observations), list(blockers), 0

    def blockers(self, case, target):
        return self._blockers

    async def run(self, case, target):
        self.runs += 1
        return self._observations.pop(0)


ASKS = Observation(said="How long will it take?", model="m")
DOWN = Observation(error="503")


def invents(call):
    return recorded_response(call, 6)


async def no_wait(_seconds):
    return None


async def run(case, driver, **options):
    return await run_case(case, driver, target=None, sleep=no_wait, **options)


async def test_results_are_counted(call, case):
    approved = approve(call, case, "Saif", NOW)
    result = await run(approved, FakeDriver(ASKS, invents(call), ASKS), repeat=3)
    assert (result.passed, len(result.failures), len(result.errors)) == (2, 1, 0)
    assert result.models == {"m"}
    assert exit_code([result]) == 1


async def test_errors_are_retried_and_never_count_as_failures(call, case):
    approved = approve(call, case, "Saif", NOW)
    recovered = await run(approved, FakeDriver(DOWN, ASKS), retries=1)
    assert (recovered.passed, recovered.errors) == (1, [])
    lost = await run(approved, FakeDriver(DOWN, DOWN), retries=1)
    assert (lost.passed, lost.failures, len(lost.errors)) == (0, [], 1)
    assert exit_code([recovered, lost]) == 2


async def test_unapproved_and_blocked_tests_are_not_replayed(call, case):
    driver = FakeDriver(ASKS)
    result = await run(case, driver)
    assert driver.runs == 0
    assert "approved" in result.errors[0]
    blocked = FakeDriver(ASKS, blockers=["no such tool"])
    result = await run(approve(call, case, "Saif", NOW), blocked)
    assert blocked.runs == 0
    assert result.errors == ["no such tool"]


def test_exit_codes():
    ok, bad, down = CaseResult("a", passed=1), CaseResult("b", failures=["x"]), CaseResult("c", errors=["x"])
    assert exit_code([ok]) == 0
    assert exit_code([ok, down]) == 2
    assert exit_code([ok, down, bad]) == 1
    assert exit_code([]) == 2  # nothing was tested


def test_two_tools_asked_for_together_are_one_step(call_data):
    call_data["events"][5]["seq"] = 6
    both = {"type": "tool_call", "seq": 5, "offset_ms": 1200, "id": "t9", "name": "look_up", "arguments": {}}
    call_data["events"].insert(5, both)
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    assert draft(call, RULE.check(call)[0]).caller_lines == ["Let me see.", "It’s 1,750 rupees."]


def test_only_the_first_step_counts_as_the_recorded_response(call_data):
    """A replay sees one step, so a test about a later one could be approved and then never fail."""
    later = [
        {"type": "tool_call", "offset_ms": 1220, "id": "t8", "name": "cancel", "arguments": {}},
        {"type": "turn", "offset_ms": 1230, "speaker": "agent", "text": "Bye"},
    ]
    call_data["events"][7:7] = later
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    seen = recorded_response(call, 6)
    assert [c.name for c in seen.tool_calls] == ["confirm"]
    assert seen.said == ""


def test_the_recorded_response_ends_at_the_callers_next_line(call_data):
    del call_data["events"][6]  # no result: the caller's line alone must end it
    seen = recorded_response(parse(CallRecord, call_data), 6)
    assert [c.arguments["minutes"] for c in seen.tool_calls] == [45]


def test_a_result_that_came_after_the_caller_spoke_is_refused(call_data):
    late = call_data["events"].pop(2)
    call_data["events"].insert(4, late)
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    with pytest.raises(DraftError, match="look_up"):
        draft(call, RULE.check(call)[0])


def test_two_findings_on_one_tool_call_get_two_tests(call_data):
    call_data["events"][5]["arguments"]["total"] = 1999
    call = parse(CallRecord, call_data)
    ids = {draft(call, ArgumentSaid("confirm", a).check(call)[0]).test_id for a in ("total", "minutes")}
    assert ids == {"call-1-6-argument-said-total", "call-1-6-argument-said-minutes"}


def test_an_expectation_with_an_unknown_field_cannot_be_approved(call, case):
    typo = parse(TestCase, {**case.model_dump(), "expect": [{**case.expect[0].model_dump(), "arguement": "x"}]})
    with pytest.raises(ApprovalError, match="arguement"):
        approve(call, typo, "Saif", NOW)


async def test_starts_are_spaced_and_retries_wait(call, case):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    approved = approve(call, case, "Saif", NOW)
    await run_case(approved, FakeDriver(ASKS, ASKS, ASKS), target=None, repeat=3, interval=4.0, sleep=sleep)
    assert waits == [0.0, 4.0, 8.0]
    waits.clear()
    await run_case(approved, FakeDriver(DOWN, DOWN, ASKS), target=None, retries=2, sleep=sleep)
    assert waits == [0.0, 5.0, 10.0]


async def test_a_test_edited_after_its_approval_is_not_replayed(call, case):
    edited = approve(call, case, "Saif", NOW).model_copy(update={"caller_lines": ["Something else."]})
    driver = FakeDriver(ASKS)
    result = await run(edited, driver)
    assert driver.runs == 0
    assert "edited after its approval" in result.errors[0]
    assert exit_code([result]) == 2


def audio_test(event_seq=5, number=1450):
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "call-1-5-heard",
            "mode": "audio",
            "origin": {"call_id": "call-1", "rule": "heard", "event_seq": event_seq},
            "started_at": "2026-12-18T15:44:24+05:00",
            "clip": {"file": "clips/a.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 20, "to_ms": 990},
            "caller_lines": ["It's 1,450 rupees."],
            "expect": [{"check": "heard_number", "number": number}],
        },
    )


def test_an_audio_test_is_verified_on_what_was_heard_on_the_call(call):
    assert verify(call, audio_test()) == ["heard 'It’s 1,750 rupees.', which does not hold the number 1450"]
    assert verify(call, audio_test(number=1750)) == []


def test_an_audio_test_must_come_from_a_caller_line(call):
    with pytest.raises(ApprovalError, match="caller"):
        verify(call, audio_test(event_seq=1))


def test_an_audio_test_is_approved_only_by_someone_who_listened(call):
    at = datetime(2026, 12, 22, tzinfo=UTC)
    with pytest.raises(ApprovalError, match="listen"):
        approve(call, audio_test(), "Saif", at)
    approved = approve(call, audio_test(), "Saif", at, listened=True)
    assert approved.approval is not None and approved.approval.listened is True
    assert is_approved(approved)


def test_a_clip_runs_from_the_event_before_the_line_to_when_it_was_heard(call):
    from voiceregress.regression.draft import clip_bounds

    assert clip_bounds(call, 5) == (900, 990)
    assert clip_bounds(call, 5, from_ms=850) == (850, 990)
    with pytest.raises(DraftError, match="caller line"):
        clip_bounds(call, 6)


def test_an_audio_draft_holds_what_was_said_and_what_must_be_heard(call):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=900, to_ms=990)
    case = draft_audio(call, 5, said="It's 1,450 rupees.", heard=None, number=1450, clip=clip)
    assert (case.mode, case.test_id, case.caller_lines) == ("audio", "call-1-5-heard", ["It's 1,450 rupees."])
    assert verify(call, case)  # the call heard 1,750
    with pytest.raises(DraftError, match="what must be heard"):
        draft_audio(call, 5, said="x", heard=None, number=None, clip=clip)


def test_a_later_step_is_refused_when_the_record_cannot_order_its_steps(call_data):
    call_data["steps_in_order"] = False
    call = _later_step(call_data, LOOK_UP, FOUND)
    with pytest.raises(DraftError, match="order"):
        draft(call, RULE.check(call)[0])
    del call_data["events"][5:7]
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    first = parse(CallRecord, call_data)
    assert draft(first, RULE.check(first)[0]).already_done is None  # a first step drafts as before


def test_a_number_a_tool_gave_counts_only_when_the_rule_says_so(call_data):
    """A tool that lists free times has not chosen one for the caller (the clinic, Milestone 5); a tool that worked out
    the total gave it. So tool results count only with ``from_tools``."""
    told = {**FOUND, "content": "Delivery takes 45 minutes."}
    call = _later_step(call_data, LOOK_UP, told)
    assert [f.event_seq for f in RULE.check(call)] == [8]
    assert ArgumentSaid("confirm", "minutes", "minutes", from_tools=True).check(call) == []


def test_a_test_with_a_field_this_version_does_not_know_is_not_approved(call, case):
    newer = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "replay_from": 3})
    with pytest.raises(ApprovalError, match="replay_from"):
        approve(call, newer, "Saif", NOW)


async def test_a_test_with_a_field_this_version_does_not_know_does_not_run(call, case):
    newer = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "replay_from": 3})
    newer.approval = Approval(by="a newer release", at=NOW, content_hash=content_hash(newer))
    assert is_approved(newer)
    driver = FakeDriver(ASKS)
    result = await run(newer, driver)
    assert driver.runs == 0
    assert any("replay_from" in e for e in result.errors)


class SlowDriver:
    """Counts how many replays are open at once: an audio replay holds a recogniser connection while it runs."""

    def __init__(self, mode, seen):
        self.mode, self._seen, self.open, self.most = mode, seen, 0, 0

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        self.open += 1
        self.most = max(self.most, self.open)
        await asyncio.sleep(0.02)
        self.open -= 1
        return self._seen


async def test_audio_replays_never_overlap(call):
    """LiveKit's free plan allows 5 recognisers at once; replays started on a timer overlapped and went past it."""
    approved = approve(call, audio_test(), "Saif", NOW, listened=True)
    driver = SlowDriver("audio", Observation(heard="It's 1,450 rupees.", model="stt"))
    result = await run_case(approved, driver, target=None, repeat=4, interval=0.0)
    assert driver.most == 1
    assert result.passed == 4


async def test_audio_replays_wait_the_interval_after_the_last_one(call):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    approved = approve(call, audio_test(), "Saif", NOW, listened=True)
    driver = SlowDriver("audio", Observation(heard="It's 1,450 rupees.", model="stt"))
    await run_case(approved, driver, target=None, repeat=3, interval=8.0, sleep=sleep)
    assert waits == [0.0, 8.0, 8.0]


async def test_transcript_replays_still_start_on_their_timer(call, case):
    driver = SlowDriver("transcript", ASKS)
    await run_case(approve(call, case, "Saif", NOW), driver, target=None, repeat=3, interval=0.0)
    assert driver.most == 3


NUDGE = {"type": "note", "offset_ms": 1100, "role": "developer", "text": "You said nothing. Continue the call."}


def test_a_note_before_the_callers_lines_stays_in_the_history(call_data):
    call_data["events"].insert(1, {"seq": 0, **NUDGE})
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    case = draft(call, RULE.check(call)[0])
    assert [s.type for s in case.history] == ["turn", "note", "tool_call", "tool_result"]
    assert case.already_done is None


def test_a_failure_right_after_a_note_answers_it(call_data):
    """order-agent's nudge: the agent's turn came back empty, its code said so, and the agent's answer failed."""
    call = _later_step(call_data, {"type": "turn", "offset_ms": 1000, "speaker": "agent", "text": "Okay."}, NUDGE)
    case = draft(call, RULE.check(call)[0])
    assert [s.type for s in case.already_done or []] == ["turn", "note"]
    assert verify(call, case)
    assert recorded_response(call, 8).said == ""  # "Okay." was the step before the note


def test_check_shows_a_note():
    from voiceregress.cli.main import _describe
    from voiceregress.schema.calls import NoteEvent

    assert _describe(NoteEvent(seq=1, offset_ms=0, role="developer", text="Continue.")) == "note (developer): Continue."


def test_on_a_record_out_of_order_the_step_after_a_note_still_drafts(call_data):
    """A note is added between two replies, so the step after it is a whole reply even where a reply's own steps may be
    out of order (Pipecat); the step after a tool's result is still refused there."""
    call_data["steps_in_order"] = False
    call = _later_step(call_data, LOOK_UP, FOUND, NUDGE)
    case = draft(call, RULE.check(call)[0])
    assert [s.type for s in case.already_done or []] == ["tool_call", "tool_result", "note"]


def test_a_draft_keeps_each_steps_signature(call_data):
    call_data["events"][0]["signature"] = "dGV4dA=="
    call_data["events"][1]["signature"] = "Y2FsbA=="
    call = parse(CallRecord, call_data)
    case = draft(call, RULE.check(call)[0])
    assert [getattr(s, "signature", None) for s in case.history] == ["dGV4dA==", "Y2FsbA==", None]


async def test_repeats_that_fail_and_repeats_that_could_not_run_make_a_failure(call, case):
    approved = approve(call, case, "Saif", NOW)
    result = await run(approved, FakeDriver(ASKS, invents(call), DOWN), repeat=3, retries=0)
    assert (result.passed, len(result.failures), len(result.errors)) == (1, 1, 1)
    assert exit_code([result]) == 1  # a failure was seen: the errors do not hide it


def test_an_audio_draft_needs_a_caller_line_and_what_the_caller_said(call):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=900, to_ms=990)
    with pytest.raises(DraftError, match="what the caller really said"):
        draft_audio(call, 5, said="  ", heard="karahi", number=None, clip=clip)
    with pytest.raises(DraftError, match="caller line"):
        draft_audio(call, 6, said="x", heard="karahi", number=None, clip=clip)  # the agent's line
    case = draft_audio(call, 5, said="  It's zero.  ", heard=None, number=0, clip=clip)
    assert case.caller_lines == ["It's zero."]
    assert [(e.check, e.number) for e in case.expect] == [("heard_number", 0)]


def test_a_clip_ends_where_it_is_told_to(call):
    from voiceregress.regression.draft import clip_bounds

    assert clip_bounds(call, 5, to_ms=1200) == (900, 1200)


def test_an_audio_approval_without_the_listening_is_not_an_approval(call):
    """The approval is not part of the test's hash: one edited by hand would otherwise run as approved."""
    approved = approve(call, audio_test(), "Saif", datetime(2026, 12, 22, tzinfo=UTC), listened=True)
    edited = approved.model_copy(update={"approval": approved.approval.model_copy(update={"listened": None})})
    assert is_approved(approved) and not is_approved(edited)


def test_a_run_says_why_an_audio_approval_does_not_count(call):
    from voiceregress.regression.run import run_case

    approved = approve(call, audio_test(), "Saif", datetime(2026, 12, 22, tzinfo=UTC), listened=True)
    edited = approved.model_copy(update={"approval": approved.approval.model_copy(update={"listened": None})})
    result = asyncio.run(run_case(edited, driver=None, target=None))
    assert result.errors == ["not approved: the approval does not say the clip was listened to"]


def test_a_tool_that_raised_stays_one_that_raised_in_the_draft(call_data):
    call = _later_step(call_data, LOOK_UP, {**FOUND, "ok": False, "content": "KeyError: 'day'", "raised": True})
    [result] = [s for s in draft(call, RULE.check(call)[0]).already_done or [] if s.type == "tool_result"]
    assert (result.ok, result.raised) == (False, True)


def test_a_tool_that_refused_is_an_answer_in_the_draft(call_data):
    call = _later_step(call_data, LOOK_UP, {**FOUND, "ok": False, "content": '{"ok": false}'})
    [answer] = [s for s in draft(call, RULE.check(call)[0]).already_done or [] if s.type == "tool_result"]
    assert (answer.ok, answer.raised) == (False, None)  # a refusal is an answer, not a crash


def test_what_the_agent_said_in_the_failing_step_is_its_recorded_response(call_data):
    call = _later_step(call_data, LOOK_UP, FOUND)
    events = [e for e in call_data["events"]]
    at = next(i for i, e in enumerate(events) if e["type"] == "tool_call" and e["name"] == "confirm")
    call_data["events"][at:at] = [{"type": "turn", "offset_ms": 1180, "speaker": "agent", "text": "So that is it."}]
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    confirm = next(e.seq for e in call.events if getattr(e, "name", None) == "confirm")
    assert recorded_response(call, confirm).said == "So that is it."


def test_the_judged_step_stops_at_a_note_of_the_agents_code(call_data):
    """A finding before a note must not be judged on the agent's answer to the note."""
    nudge = {"type": "note", "offset_ms": 1150, "role": "developer", "text": "You said nothing. Go on."}
    okay = {"type": "turn", "offset_ms": 1100, "speaker": "agent", "text": "Okay."}
    call = _later_step(call_data, okay, nudge)
    okay_seq = next(e.seq for e in call.events if getattr(e, "text", None) == "Okay.")
    assert recorded_response(call, okay_seq).tool_calls == ()


def test_verify_refuses_a_test_whose_already_done_was_changed(call_data):
    call = _later_step(call_data, LOOK_UP, FOUND)
    case = draft(call, RULE.check(call)[0])
    assert verify(call, case)
    extra = [case.already_done[0].model_copy(update={"id": "t7"}), *case.already_done[:1], case.already_done[-1]]
    extra.insert(2, case.already_done[-1].model_copy(update={"call_id": "t7"}))
    renamed = [
        case.already_done[0].model_copy(update={"id": "t5"}),
        case.already_done[1].model_copy(update={"call_id": "t5"}),
    ]
    for changed in (None, extra, renamed):  # left out; a step added; another call
        edited = case.model_copy(update={"already_done": changed})
        with pytest.raises(ApprovalError, match="already_done"):
            verify(call, edited)
    words = case.model_copy(
        update={"already_done": [case.already_done[0], case.already_done[1].model_copy(update={"content": "y"})]}
    )
    assert verify(call, words)  # what the steps say may be corrected; which steps they are may not


def test_two_results_for_one_call_cannot_be_drafted(call_data):
    call = _later_step(call_data, LOOK_UP, FOUND, {**FOUND, "offset_ms": 1160, "content": "again"})
    with pytest.raises(DraftError, match="two results"):
        draft(call, RULE.check(call)[0])
