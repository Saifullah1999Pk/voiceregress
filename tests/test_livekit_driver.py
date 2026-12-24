import asyncio
from typing import Any

import pytest

pytest.importorskip("livekit.agents")
from livekit.agents import Agent, function_tool, llm

from voiceregress.adapters.livekit.transcript import TranscriptDriver
from voiceregress.evaluation.checks import judge
from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.draft import draft
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import NotSaidCheck, TestCase


class FakeStream(llm.LLMStream):
    async def _run(self) -> None:
        for step in self._llm.steps:
            if isinstance(step, Exception):
                raise step
            if isinstance(step, float):
                await asyncio.sleep(step)
                continue
            self._event_ch.send_nowait(llm.ChatChunk(id="1", delta=step))


class FakeLLM(llm.LLM):
    def __init__(self, *steps: Any) -> None:
        super().__init__()
        self.steps = steps

    closed = False

    async def aclose(self) -> None:
        self.closed = True

    @property
    def model(self) -> str:
        return "fake-1"

    def chat(self, *, chat_ctx, tools=None, conn_options=None, **_: Any) -> FakeStream:
        self.asked, self.tools, self.options = chat_ctx, tools, conn_options
        return FakeStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


ran: list[str] = []


@function_tool
async def confirm(total: int, minutes: int) -> str:
    """Confirm."""
    ran.append("confirm")
    return "done"


def calls(arguments: str) -> llm.ChoiceDelta:
    call = llm.FunctionToolCall(name="confirm", arguments=arguments, call_id="c1")
    return llm.ChoiceDelta(role="assistant", tool_calls=[call])


def target(model, seen=None):
    def build(agent_inputs, started_at):
        if seen is not None:
            seen.append((agent_inputs, started_at))
        return Agent(instructions="Be brief.", tools=[confirm], llm=model)

    return build


@pytest.fixture
def case(call_data):
    call = parse(CallRecord, call_data)
    return draft(call, ArgumentSaid("confirm", "minutes").check(call)[0])


async def test_the_agent_gets_the_recorded_conversation_and_its_tools_never_run(case):
    model, seen = (
        FakeLLM(llm.ChoiceDelta(content="One "), llm.ChoiceDelta(content="moment."), calls('{"minutes": 45}')),
        [],
    )
    result = await TranscriptDriver().run(case, target(model, seen))
    assert (result.said, result.model, result.error) == ("One moment.", "fake-1", None)
    assert [(c.name, c.arguments) for c in result.tool_calls] == [("confirm", {"minutes": 45})]
    assert ran == []
    assert model.closed
    assert seen == [({"goal": "dinner"}, case.started_at)]
    items = [(i.type, getattr(i, "role", None)) for i in model.asked.items]
    assert items == [
        ("message", "system"),
        ("message", "assistant"),
        ("function_call", None),
        ("function_call_output", None),
        ("message", "user"),
        ("message", "user"),
    ]
    assert model.asked.items[0].text_content == "Be brief."
    assert model.asked.items[3].output == "found"
    assert model.asked.items[5].text_content == "It’s 1,750 rupees."
    assert len(model.tools) == 1


async def test_a_provider_failure_or_a_timeout_is_an_error(case):
    down = await TranscriptDriver().run(case, target(FakeLLM(RuntimeError("503"))))
    assert "503" in down.error
    slow = await TranscriptDriver(timeout=0.05).run(case, target(FakeLLM(5.0)))
    assert "0.05" in slow.error


async def test_arguments_that_are_not_json_are_shown_as_they_came(case):
    result = await TranscriptDriver().run(case, target(FakeLLM(calls("{oops"))))
    assert result.tool_calls[0].arguments == {"invalid_json": "{oops"}


async def test_blockers_are_found_before_anything_runs(case):
    driver = TranscriptDriver()
    assert driver.blockers(case, target(FakeLLM())) == []
    assert "audio" in driver.blockers(case.model_copy(update={"mode": "audio"}), target(FakeLLM()))[0]
    assert "no model" in driver.blockers(case, target(None))[0]
    renamed = case.model_copy(update={"expect": [case.expect[0].model_copy(update={"tool": "gone"})]})
    assert "gone" in driver.blockers(renamed, target(FakeLLM()))[0]

    def broken(agent_inputs, started_at):
        raise RuntimeError("no key")

    assert "no key" in driver.blockers(case, broken)[0]
    assert "Agent" in driver.blockers(case, lambda i, s: "x")[0]


async def test_an_argument_the_tool_lost_blocks_the_test(case):
    renamed = case.model_copy(update={"expect": [case.expect[0].model_copy(update={"argument": "eta"})]})
    assert "eta" in TranscriptDriver().blockers(renamed, target(FakeLLM()))[0]
    wanted = parse(
        TestCase, {**case.model_dump(), "expect": [{"check": "tool_called", "tool": "confirm", "arguments": {"x": 1}}]}
    )
    assert "x" in TranscriptDriver().blockers(wanted, target(FakeLLM()))[0]


async def test_an_agent_that_exits_or_is_built_wrong_is_a_blocker(case):
    def exits(agent_inputs, started_at):
        raise SystemExit("GOOGLE_API_KEY is not set")

    assert "GOOGLE_API_KEY" in TranscriptDriver().blockers(case, exits)[0]
    assert "GOOGLE_API_KEY" in (await TranscriptDriver().run(case, exits)).error

    def twice(agent_inputs, started_at):
        return Agent(instructions="x", tools=[confirm, function_tool(confirm_again, name="confirm")], llm=FakeLLM())

    assert TranscriptDriver().blockers(case, twice) != []


async def confirm_again(total: int) -> str:
    """Again."""
    return ""


async def test_what_the_agent_starts_with_is_part_of_the_conversation(case):
    model, start = FakeLLM(llm.ChoiceDelta(content="Hi")), llm.ChatContext.empty()
    start.add_message(role="system", content="The kitchen is closed.")
    await TranscriptDriver().run(
        case, lambda i, s: Agent(instructions="Be brief.", chat_ctx=start, tools=[confirm], llm=model)
    )
    assert [i.text_content for i in model.asked.items[:2]] == ["Be brief.", "The kitchen is closed."]


def test_a_check_on_words_needs_no_tool(case):
    words = NotSaidCheck(pattern="goodbye")
    model = FakeLLM(llm.ChoiceDelta(role="assistant", content="Goodbye."))
    case = case.model_copy(update={"expect": [words]})
    driver = TranscriptDriver()
    assert driver.blockers(case, target(model)) == []
    assert judge(case, asyncio.run(driver.run(case, target(model)))) != []


async def test_a_later_step_goes_on_from_what_the_agent_already_did(case):
    done = [
        {"type": "turn", "speaker": "agent", "text": "One moment."},
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {"n": 2}},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "total 1750"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeLLM(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    items = model.asked.items[-4:]
    assert [(i.type, getattr(i, "role", None)) for i in items] == [
        ("message", "user"),
        ("message", "assistant"),
        ("function_call", None),
        ("function_call_output", None),
    ]
    assert (items[2].name, items[2].arguments, items[3].name, items[3].output) == (
        "quote",
        '{"n": 2}',
        "quote",
        "total 1750",
    )


class FakeGemini(FakeLLM):
    """LiveKit's Google plugin keeps thought signatures by tool call id and sends them with those calls."""

    def __init__(self, *steps: Any) -> None:
        super().__init__(*steps)
        self._thought_signatures: dict[str, bytes] = {"q2": b"real"}


async def test_calls_in_the_replayed_turn_carry_googles_placeholder_signature(case):
    """Gemini 3 refuses a function call of the current turn with no thought signature: one recorded with none gets the
    placeholder, on the first call of its batch."""
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}},
        {"type": "tool_call", "id": "q2", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
        {"type": "tool_result", "call_id": "q2", "ok": True, "content": "b"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeGemini(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    assert model._thought_signatures == {"q1": b"skip_thought_signature_validator", "q2": b"real"}
    first = FakeGemini(calls('{"minutes": 45}'))
    await TranscriptDriver().run(case, target(first))
    assert first._thought_signatures == {"q2": b"real"}  # earlier turns are sent as before


async def test_calls_made_together_stay_one_step(case):
    done = [
        {"type": "tool_call", "id": "b1", "name": "quote", "arguments": {}},
        {"type": "tool_call", "id": "b2", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "b1", "ok": True, "content": "a"},
        {"type": "tool_result", "call_id": "b2", "ok": True, "content": "b"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeLLM(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    b1, b2 = model.asked.items[-4:-2]
    alone = next(i for i in model.asked.items if i.type == "function_call")  # the history's one call
    assert b1.group_id is not None and b1.group_id == b2.group_id
    assert alone.group_id != b1.group_id


async def test_a_note_is_sent_in_its_role(case):
    note = {"type": "note", "role": "developer", "text": "You said nothing. Continue the call."}
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": [note]})
    model = FakeLLM(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    last = model.asked.items[-1]
    assert (last.type, last.role, last.text_content) == ("message", "developer", "You said nothing. Continue the call.")


async def test_a_recorded_signature_is_sent_instead_of_the_placeholder(case):
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}, "signature": "AWNhbGw="},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
    ]
    signed = case.model_dump(mode="json", exclude_none=True)
    signed["history"][1]["signature"] = "AnRleHQ="  # the history's tool call t1
    later = parse(TestCase, {**signed, "already_done": done})
    model = FakeGemini(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    assert model._thought_signatures == {"q1": b"\x01call", "t1": b"\x02text", "q2": b"real"}


async def test_signatures_reach_a_model_inside_a_wrapper(case):
    """order-agent hedges two models (``models``); LiveKit's FallbackAdapter keeps ``_llm_instances``."""
    inner = FakeGemini()
    outer = FakeLLM(calls('{"minutes": 45}'))
    outer.models = [inner]
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}, "signature": "AWNhbGw="},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    await TranscriptDriver().run(later, target(outer))
    assert inner._thought_signatures["q1"] == b"\x01call"


async def test_a_tool_that_raised_reaches_the_model_as_an_error(case):
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}},
        {"type": "tool_call", "id": "q2", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q1", "ok": False, "content": "boom", "raised": True},
        {"type": "tool_result", "call_id": "q2", "ok": False, "content": '{"ok": false}'},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeLLM(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    crashed, refused = model.asked.items[-2:]
    assert (crashed.is_error, refused.is_error) == (True, False)


async def test_words_and_tool_calls_of_one_step_are_one_message_of_the_model(case):
    """LiveKit groups an assistant message with the calls of its step: OpenAI then gets one message with both."""
    from livekit.agents.llm._provider_format.utils import group_tool_calls

    done = [
        {"type": "turn", "speaker": "agent", "text": "One moment."},
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeLLM(calls('{"minutes": 45}'))
    await TranscriptDriver().run(later, target(model))
    groups = group_tool_calls(model.asked)
    step = next(g for g in groups if any(getattr(c, "call_id", None) == "q1" for c in g.tool_calls))
    assert step.message is not None and step.message.text_content == "One moment."


async def test_only_a_batch_with_no_signature_gets_the_placeholder_on_its_first_call(case):
    """Gemini signs the first call of a step; Pipecat's adapter leaves the rest unsigned too."""
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}, "signature": "UkVBTA=="},
        {"type": "tool_call", "id": "q2", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
        {"type": "tool_result", "call_id": "q2", "ok": True, "content": "b"},
        {"type": "turn", "speaker": "agent", "text": "And one more."},
        {"type": "tool_call", "id": "q3", "name": "quote", "arguments": {}},
        {"type": "tool_call", "id": "q4", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q3", "ok": True, "content": "c"},
        {"type": "tool_result", "call_id": "q4", "ok": True, "content": "d"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeGemini(calls('{"minutes": 45}'))
    model._thought_signatures = {}
    await TranscriptDriver().run(later, target(model))
    assert model._thought_signatures == {"q1": b"REAL", "q3": b"skip_thought_signature_validator"}


@pytest.mark.parametrize("where", ["models", "_llm_instances"])
def test_signature_stores_are_found_inside_a_wrapper(where):
    from voiceregress.adapters.livekit.transcript import _signature_stores

    inner = FakeGemini()
    wrapper = type("Wrapper", (), {where: [inner]})()
    assert _signature_stores(wrapper) == [inner._thought_signatures]


async def test_what_livekit_sends_gemini_holds_the_note_in_place(case):
    from voiceregress.adapters.livekit.transcript import _conversation

    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
        {"type": "note", "role": "developer", "text": "The caller is quiet."},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    agent = target(FakeLLM())(later.agent_inputs, later.started_at)
    turns, _ = _conversation(later, agent).to_provider_format("google")
    assert turns[-1]["role"] == "user" and "The caller is quiet." in str(turns[-1]["parts"])


async def test_a_batch_signed_on_any_call_gets_no_placeholder(case):
    done = [
        {"type": "tool_call", "id": "q1", "name": "quote", "arguments": {}},
        {"type": "tool_call", "id": "q2", "name": "quote", "arguments": {}, "signature": "UkVBTA=="},
        {"type": "tool_result", "call_id": "q1", "ok": True, "content": "a"},
        {"type": "tool_result", "call_id": "q2", "ok": True, "content": "b"},
    ]
    later = parse(TestCase, {**case.model_dump(mode="json", exclude_none=True), "already_done": done})
    model = FakeGemini(calls('{"minutes": 45}'))
    model._thought_signatures = {}
    await TranscriptDriver().run(later, target(model))
    assert model._thought_signatures == {"q2": b"REAL"}
