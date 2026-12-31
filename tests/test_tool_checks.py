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
        (6, (7,), ToolAcceptedCheck(tool="confirm", refused={"total": 1750, "minutes": 45}))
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


def test_no_call_of_the_tool_fails_when_the_test_needs_a_call(refused, call):
    refused = refused.model_copy(update={"expect": [refused.expect[0].model_copy(update={"called": True})]})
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
    with pytest.raises(ApprovalError, match="takes the call"):  # the call's 45 minutes: this check takes them
        verify(call, refused, CHECKS)
    assert verify(call, refused, {"confirm": picky})  # this check refuses the call's: the test detects it
    with pytest.raises(ApprovalError, match="tool_checks"):
        verify(call, refused)


def test_approval_needs_a_check_that_refuses_what_the_call_did(refused, call):
    with pytest.raises(ApprovalError, match="takes the call"):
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
        return None if arguments.get("minutes") == 50 else "not 50"

    approved = approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky})
    checks = {"confirm": soon}
    result = await run_case(approved, Driver(confirming(50), confirming(20)), None, repeat=2, tool_checks=checks)
    assert (result.passed, len(result.failures), result.errors) == (1, 1, [])


async def test_run_refuses_a_test_whose_check_is_not_named(refused, call):
    approved = approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky})
    driver = Driver(confirming(45))
    result = await run_case(approved, driver, None)
    assert result.errors and "tool_checks" in result.errors[0] and not result.passed
    assert len(driver.seen) == 1  # the agent's model was never asked: the test could not be judged anyway


def test_the_check_kind_survives_a_save_and_reload(refused):
    again = parse(TestCase, refused.model_dump(mode="json", exclude_none=True))
    assert again.expect == refused.expect and again.expect[0].refused == {"total": 1750, "minutes": 45}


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


# Review of Milestone 32.
def test_the_drafted_test_keeps_the_refused_arguments(refused, call):
    assert refused.expect == [ToolAcceptedCheck(tool="confirm", refused={"total": 1750, "minutes": 45})]


def test_approval_needs_the_check_to_refuse_the_recorded_call_whatever_else_fails(refused, call):
    from voiceregress.schema.cases import NotSaidCheck

    def everything(arguments, agent_inputs):
        return None

    also = refused.model_copy(update={"expect": [*refused.expect, NotSaidCheck(pattern="minutes")]})
    with pytest.raises(ApprovalError, match="takes the call"):
        verify(call, also, {"confirm": everything})


def test_the_refused_arguments_are_required_and_must_be_the_recorded_calls(refused, call):
    with pytest.raises(SchemaError, match="refused"):
        parse(
            TestCase,
            {
                **refused.model_dump(mode="json", exclude_none=True),
                "expect": [{"check": "tool_accepted", "tool": "confirm"}],
            },
        )
    edited = refused.model_copy(update={"expect": [ToolAcceptedCheck(tool="confirm", refused={"minutes": -1})]})
    with pytest.raises(ApprovalError, match="not a call of confirm"):
        verify(call, edited, {"confirm": picky})


def test_refused_arguments_that_were_not_valid_json_stay_refused(refused, call):
    from voiceregress.regression.tool_checks import still_refused
    from voiceregress.schema.cases import INVALID_JSON

    bad = refused.model_copy(update={"expect": [ToolAcceptedCheck(tool="confirm", refused={INVALID_JSON: "{oops"})]})

    def strict(arguments, agent_inputs):
        return None if arguments["minutes"] >= 30 else "soon"

    assert still_refused(bad, {"confirm": strict}, call.agent_inputs) == []


async def test_run_refuses_a_check_that_now_takes_the_call_it_was_approved_on(refused, call):
    approved = approve(call, refused, "Saif", NOW, tool_checks={"confirm": picky})
    driver = Driver(confirming(45))
    result = await run_case(approved, driver, None, tool_checks={"confirm": lambda a, i: None})
    assert result.errors and "approved on" in result.errors[0] and len(driver.seen) == 1


def test_not_calling_the_tool_passes_unless_the_test_needs_a_call(refused, call):
    told = check_tools(refused, Observation(said="We close at ten."), CHECKS, call.agent_inputs)
    assert judge(refused, told) == []
    needs = refused.model_copy(update={"expect": [refused.expect[0].model_copy(update={"called": True})]})
    reasons = judge(needs, check_tools(needs, Observation(said="We close at ten."), CHECKS, call.agent_inputs))
    assert reasons and "expected confirm" in reasons[0]


def test_a_check_that_exits_is_an_error(refused, call):
    import sys

    with pytest.raises(ToolCheckError, match="SystemExit"):
        check_tools(refused, confirming(40), {"confirm": lambda a, i: sys.exit(0)}, call.agent_inputs)


def test_a_check_cannot_change_the_tests_inputs(refused, call):
    def meddles(arguments, agent_inputs):
        agent_inputs.setdefault("menu", []).append("x")
        arguments["minutes"] = 0
        return None

    inputs = {"menu": []}
    seen = confirming(40)
    check_tools(refused, seen, {"confirm": meddles}, inputs)
    assert inputs == {"menu": []} and seen.tool_calls[0].arguments["minutes"] == 40


def test_only_the_tools_own_calls_are_checked_and_judged(refused, call):
    other = ToolCall(id="o", name="other", arguments={"minutes": 1})
    seen = Observation(tool_calls=(other, *confirming(40).tool_calls))
    assert judge(refused, check_tools(refused, seen, CHECKS, call.agent_inputs)) == []


def test_a_result_that_was_taken_is_no_refusal(call_data):
    call_data["events"][6]["ok"] = True
    assert build_rule({"rule": "tool_refused", "tool": "confirm"}).check(parse(CallRecord, call_data)) == []


def test_a_tool_that_raised_counts_when_the_rule_says_so(call_data):
    """LiveKit's tools refuse by raising ToolError, recorded as raised."""
    call_data["events"][6]["raised"] = True
    rule = build_rule({"rule": "tool_refused", "tool": "confirm", "raised": True})
    assert [f.event_seq for f in rule.check(parse(CallRecord, call_data))] == [6]


def test_only_the_checks_asked_for_are_loaded(tmp_path):
    from voiceregress.cli.config import load_config, load_tool_checks

    (tmp_path / "checks_two.py").write_text("def ok(arguments, agent_inputs):\n    return None\n", encoding="utf-8")
    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ntarget: a:b\nrules: []\ntool_checks:\n  confirm: checks_two:ok\n  other: checks_two:missing\n",
        encoding="utf-8",
    )
    config = load_config(tmp_path / "voiceregress.yaml")
    assert set(load_tool_checks(config, {"confirm"})) == {"confirm"}
    assert load_tool_checks(config, set()) == {}


def test_each_tools_check_reports_only_its_own_refusals(refused, call):
    both = refused.model_copy(update={"expect": [*refused.expect, ToolAcceptedCheck(tool="other", refused={})]})
    seen = Observation(tool_calls=(*confirming(40).tool_calls, ToolCall(id="o", name="other", arguments={})))
    reasons = judge(both, check_tools(both, seen, {**CHECKS, "other": lambda a, i: "no"}, call.agent_inputs))
    assert len(reasons) == 1 and "other" in reasons[0], reasons
