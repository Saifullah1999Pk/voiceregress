"""Milestone 32: the agent's own checks on a tool call. A project names a pure check per tool (its arguments and the
call's inputs -> None, or why the agent's code would refuse); a tool_accepted test passes when the model's call of that
tool is one the check accepts. No tool is run (ADR-03)."""

from datetime import UTC, datetime

import pytest

from voiceregress.evaluation.checks import judge
from voiceregress.evaluation.rules import build_rule
from voiceregress.regression.approval import ApprovalError, approve, verify
from voiceregress.regression.draft import draft
from voiceregress.regression.run import run_case
from voiceregress.regression.tool_checks import ToolCheckError, check_tools
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase, ToolAcceptedCheck, ToolCall
from voiceregress.schema.contracts import Observation

NOW = datetime(2026, 12, 31, 10, tzinfo=UTC)


def minutes_check(arguments, agent_inputs):
    """The agent's own: it refuses a delivery time under 30 minutes."""
    return None if arguments.get("minutes", 0) >= 30 else f"{arguments.get('minutes')} minutes is too soon"


def picky(arguments, agent_inputs):
    return "never" if agent_inputs.get("goal") == "dinner" else None


CHECKS = {"confirm": minutes_check}


def confirming(minutes):
    return Observation(
        said="", tool_calls=(ToolCall(id="t", name="confirm", arguments={"total": 1750, "minutes": minutes}),)
    )


@pytest.fixture
def call(call_data):
    return parse(CallRecord, call_data)


@pytest.fixture
def refused(call):
    """A test drafted from the recorded call's refused confirm (event 6, refused at 7)."""
    findings = build_rule({"rule": "tool_refused", "tool": "confirm"}).check(call)
    return draft(call, findings[0])


# The rule
def test_the_rule_finds_a_tool_call_the_agents_code_refused(call):
    findings = build_rule({"rule": "tool_refused", "tool": "confirm"}).check(call)
    assert [(f.event_seq, f.evidence, f.expectation) for f in findings] == [
        (6, (7,), ToolAcceptedCheck(tool="confirm"))
    ]
    assert "refused" in findings[0].message


def test_a_tool_that_raised_is_no_refusal(call_data):
    call_data["events"][6]["raised"] = True
    assert build_rule({"rule": "tool_refused", "tool": "confirm"}).check(parse(CallRecord, call_data)) == []


# Judging
def test_a_call_the_check_accepts_passes_and_one_it_refuses_fails(refused, call):
    assert judge(refused, check_tools(refused, confirming(40), CHECKS, call.agent_inputs)) == []
    reasons = judge(refused, check_tools(refused, confirming(20), CHECKS, call.agent_inputs))
    assert reasons and "20 minutes is too soon" in reasons[0]


def test_the_check_is_given_the_calls_inputs(refused, call):
    reasons = judge(refused, check_tools(refused, confirming(40), {"confirm": picky}, call.agent_inputs))
    assert reasons and "never" in reasons[0]


def test_no_call_of_the_tool_fails(refused, call):
    reasons = judge(refused, check_tools(refused, Observation(said="One moment."), CHECKS, call.agent_inputs))
    assert reasons and "expected confirm" in reasons[0]


def test_a_check_that_was_not_run_never_passes(refused):
    reasons = judge(refused, confirming(40))
    assert reasons and "not run" in reasons[0]


def test_arguments_that_are_not_valid_json_are_refused(refused, call):
    from voiceregress.schema.cases import INVALID_JSON

    bad = Observation(tool_calls=(ToolCall(id="t", name="confirm", arguments={INVALID_JSON: "{oops"}),))
    reasons = judge(refused, check_tools(refused, bad, CHECKS, call.agent_inputs))
    assert reasons and "not valid JSON" in reasons[0]


def test_a_check_that_raises_or_is_missing_is_an_error(refused, call):
    def broken(arguments, agent_inputs):
        raise KeyError("menu")

    with pytest.raises(ToolCheckError, match="KeyError"):
        check_tools(refused, confirming(40), {"confirm": broken}, call.agent_inputs)
    with pytest.raises(ToolCheckError, match="tool_checks"):
        check_tools(refused, confirming(40), {}, call.agent_inputs)


def test_a_check_that_returns_something_else_is_an_error(refused, call):
    with pytest.raises(ToolCheckError, match="None or"):
        check_tools(refused, confirming(40), {"confirm": lambda a, i: True}, call.agent_inputs)


# Verify, approve, run
def test_verify_runs_the_check_on_the_calls_own_call(refused, call):
    assert verify(call, refused, CHECKS) == []  # the call's 45 minutes: the check accepts it, so it detects nothing
    assert verify(call, refused, {"confirm": picky})  # this check refuses the call's: the test detects it
    with pytest.raises(ApprovalError, match="tool_checks"):
        verify(call, refused)


def test_approval_needs_a_check_that_refuses_what_the_call_did(refused, call):
    with pytest.raises(ApprovalError, match="passes on the original call"):
        approve(call, refused, "Saif", NOW, tool_checks=CHECKS)
    assert approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky}).approval


class Driver:
    mode = "transcript"

    def __init__(self, *seen):
        self.seen = list(seen)

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        return self.seen.pop(0)


async def test_run_judges_the_replayed_call_with_the_check(refused, call):
    def soon(arguments, agent_inputs):
        return None if arguments.get("minutes") == 45 else "not 45"

    approved = approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky})
    checks = {"confirm": soon}
    result = await run_case(approved, Driver(confirming(45), confirming(20)), None, repeat=2, tool_checks=checks)
    assert (result.passed, len(result.failures), result.errors) == (1, 1, [])


async def test_run_refuses_a_test_whose_check_is_not_named(refused, call):
    approved = approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky})
    driver = Driver(confirming(45))
    result = await run_case(approved, driver, None)
    assert result.errors and "tool_checks" in result.errors[0] and not result.passed
    assert len(driver.seen) == 1  # the agent's model was never asked: the test could not be judged anyway


def test_the_check_kind_survives_a_save_and_reload(refused):
    again = parse(TestCase, refused.model_dump(mode="json", exclude_none=True))
    assert again.expect == [ToolAcceptedCheck(tool="confirm")]


# The configuration
def test_the_configuration_names_a_check_per_tool(tmp_path):
    from voiceregress.cli.config import ConfigError, load_config, load_tool_checks

    (tmp_path / "checks_here.py").write_text("def ok(arguments, agent_inputs):\n    return None\n", encoding="utf-8")
    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ntarget: a:b\nrules: []\ntool_checks:\n  confirm: checks_here:ok\n", encoding="utf-8"
    )
    checks = load_tool_checks(load_config(tmp_path / "voiceregress.yaml"))
    assert checks["confirm"]({}, {}) is None
    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ntarget: a:b\nrules: []\ntool_checks:\n  confirm: checks_here:missing\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="confirm"):
        load_tool_checks(load_config(tmp_path / "voiceregress.yaml"))
    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ntarget: a:b\nrules: []\ntool_checks:\n  confirm: not a function\n", encoding="utf-8"
    )
    with pytest.raises((ConfigError, SchemaError)):
        load_config(tmp_path / "voiceregress.yaml")
