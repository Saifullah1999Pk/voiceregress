from datetime import UTC, datetime

import pytest

from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.approval import ApprovalError, approve, is_approved, verify
from voiceregress.regression.draft import DraftError, draft
from voiceregress.regression.run import exit_code, run_case
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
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


def test_a_failure_in_a_later_step_of_the_reply_is_refused(call_data):
    look_up = {
        "type": "tool_call",
        "seq": 100,
        "offset_ms": 1100,
        "id": "t9",
        "name": "look_up",
        "arguments": {},
    }
    found = {"type": "tool_result", "seq": 0, "offset_ms": 1150, "call_id": "t9", "ok": True, "content": "x"}
    call_data["events"][5:5] = [look_up, found]
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    with pytest.raises(DraftError, match="look_up"):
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
    from voiceregress.regression.draft import recorded_response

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
