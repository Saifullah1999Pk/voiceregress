"""A test must fail on the call it came from, and a person approves exactly that content (ADR-04)."""

from __future__ import annotations

from datetime import datetime

from voiceregress.evaluation.checks import judge
from voiceregress.regression.draft import DraftError, recorded_response
from voiceregress.schema.base import unknown_fields
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import Approval, TestCase, content_hash


class ApprovalError(ValueError):
    """The test cannot be verified or approved; the message says why."""


def verify(call: CallRecord, case: TestCase) -> list[str]:
    """Why the test fails on what the agent did on the original call. Empty: it does not detect the problem."""
    if case.origin.call_id != call.call_id:
        raise ApprovalError(f"the test comes from call {case.origin.call_id}, not {call.call_id}")
    try:
        return judge(case, recorded_response(call, case.origin.event_seq))
    except DraftError as exc:
        raise ApprovalError(str(exc)) from exc


def approve(call: CallRecord, case: TestCase, by: str, at: datetime) -> TestCase:
    if unknown := [name for expected in case.expect for name in unknown_fields(expected)]:
        raise ApprovalError(f"an expectation has a field this version does not know: {', '.join(unknown)}")
    if not verify(call, case):
        raise ApprovalError("the test passes on the original call, so it does not detect the problem")
    if not by.strip():
        raise ApprovalError("an approval needs the approver's name")
    return case.model_copy(update={"approval": Approval(by=by.strip(), at=at, content_hash=content_hash(case))})


def is_approved(case: TestCase) -> bool:
    return case.approval is not None and case.approval.content_hash == content_hash(case)
