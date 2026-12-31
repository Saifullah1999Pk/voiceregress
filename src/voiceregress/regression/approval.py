"""A test must fail on the call it came from, and a person approves exactly that content (ADR-04)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from voiceregress.evaluation.checks import judge, judge_decision
from voiceregress.regression.draft import DraftError, answer_to, recorded_response, recorded_steps
from voiceregress.regression.tool_checks import (
    ToolCheckError,
    ToolChecks,
    check_tools,
    refused_on_the_call,
    still_refused,
)
from voiceregress.schema.base import unknown_fields
from voiceregress.schema.calls import CallRecord, TurnEvent
from voiceregress.schema.cases import (
    CLIP_MODES,
    HEARING_MODES,
    Approval,
    Step,
    TestCase,
    ToolCall,
    ToolResult,
    content_hash,
)
from voiceregress.schema.contracts import Observation


class ApprovalError(ValueError):
    """The test cannot be verified or approved; the message says why."""


def verify(call: CallRecord, case: TestCase, tool_checks: ToolChecks | None = None) -> list[str]:
    """Why the test fails on what the agent did on the original call. Empty: it does not detect the problem. The
    project's checks of its tools judge the call's own tool calls, as they will judge a replay's."""
    try:
        if problems := still_refused(case, tool_checks, call.agent_inputs):
            raise ApprovalError(problems[0])
        return _verify(call, case, tool_checks)
    except ToolCheckError as exc:
        raise ApprovalError(str(exc)) from exc


def _checked(
    case: TestCase, seen: Observation, tool_checks: ToolChecks | None, agent_inputs: dict[str, Any]
) -> Observation:
    """The recorded step with the checks run on it; a test of a tool needs a call of it the check refuses there."""
    seen = check_tools(case, seen, tool_checks, agent_inputs)
    if problems := refused_on_the_call(case, seen):
        raise ApprovalError(problems[0])
    return seen


def _verify(call: CallRecord, case: TestCase, tool_checks: ToolChecks | None) -> list[str]:
    if case.origin.call_id != call.call_id:
        raise ApprovalError(f"the test comes from call {case.origin.call_id}, not {call.call_id}")
    if case.mode in CLIP_MODES:
        line = next((e for e in call.events if e.seq == case.origin.event_seq), None)
        if not isinstance(line, TurnEvent) or line.speaker != "caller":
            raise ApprovalError(f"event {case.origin.event_seq} of call {call.call_id} is not a caller line")
        if case.mode in HEARING_MODES:
            return judge(case, Observation(heard=line.text))  # what was heard on the call: no recogniser, no cost
        try:  # and what the agent did with it on the call
            done = answer_to(call, case.origin.event_seq)
        except DraftError as exc:
            raise ApprovalError(str(exc)) from exc
        seen = _checked(
            case,
            Observation(heard=line.text, said=done.said, tool_calls=done.tool_calls),
            tool_checks,
            call.agent_inputs,
        )
        decision = judge_decision(case, seen)
        if not decision:
            return []  # only the hearing failed on the call: that is an audio test, not a decision's (ADR-08)
        if not seen.heard.strip():  # judge stops at "heard nothing": say too why the agent's step failed
            return [*judge(case, seen), *(f"after hearing nothing: {reason}" for reason in decision)]
        return judge(case, seen)
    try:
        recorded = recorded_steps(call, case.origin.event_seq)
        if _which(case.already_done) != _which(recorded):  # the step judged is the one after these
            raise ApprovalError(
                f"already_done does not hold the agent's steps before event {case.origin.event_seq} of the call "
                f"({len(recorded or [])} of them): the replay would judge another step than the one that failed"
            )
        return judge(
            case, _checked(case, recorded_response(call, case.origin.event_seq), tool_checks, call.agent_inputs)
        )
    except DraftError as exc:
        raise ApprovalError(str(exc)) from exc


def _which(steps: list[Step] | None) -> list[tuple[str, str]]:
    """Which steps these are (their kinds and ids), whatever their words: those may be corrected."""
    named: list[tuple[str, str]] = []
    for s in steps or []:
        about = s.id if isinstance(s, ToolCall) else s.call_id if isinstance(s, ToolResult) else ""
        named.append((s.type, about))
    return named


def approve(
    call: CallRecord,
    case: TestCase,
    by: str,
    at: datetime,
    *,
    listened: bool = False,
    tool_checks: ToolChecks | None = None,
) -> TestCase:
    if unknown := unknown_fields(case):
        raise ApprovalError(f"the test has a field this version does not know: {', '.join(unknown)}")
    if not verify(call, case, tool_checks):
        raise ApprovalError("the test passes on the original call, so it does not detect the problem")
    if not by.strip():
        raise ApprovalError("an approval needs the approver's name")
    if case.mode in CLIP_MODES and not listened:
        raise ApprovalError("listen to the clip first: only someone who heard it can say what the caller said")
    approval = Approval(by=by.strip(), at=at, content_hash=content_hash(case), listened=True if listened else None)
    return case.model_copy(update={"approval": approval})


def is_approved(case: TestCase) -> bool:
    """The approval is not part of the test's hash, so one of a test with a clip says again that someone listened."""
    if case.approval is None or case.approval.content_hash != content_hash(case):
        return False
    return case.mode not in CLIP_MODES or case.approval.listened is True
