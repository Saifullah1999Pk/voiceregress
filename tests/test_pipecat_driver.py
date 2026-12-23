"""Pipecat transcript replay: the agent's own model takes one step; its tools never run."""

import asyncio

import pytest

pytest.importorskip("pipecat")
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import (
    FunctionCallFromLLM,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import LLMService

from voiceregress.adapters.pipecat.transcript import ReplayAgent, TranscriptDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase

BOOK = FunctionSchema(
    name="book_appointment", description="Book", properties={"day": {"type": "string"}}, required=["day"]
)
CHECK = FunctionSchema(name="check_availability", description="Check", properties={}, required=[])


class FakeLLM(LLMService):
    def __init__(self, behaviour="book"):
        super().__init__()
        self.behaviour, self.seen, self.ran = behaviour, None, []
        self.register_function("book_appointment", self._really_book)

    async def _really_book(self, params):
        self.ran.append(params)

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if not isinstance(frame, LLMContextFrame):
            await self.push_frame(frame, direction)
            return
        self.seen = frame.context.get_messages()
        if self.behaviour == "hang":
            return
        await self.push_frame(LLMFullResponseStartFrame())
        if self.behaviour == "error":
            await self.push_error("quota exceeded")
        else:
            await self.push_frame(LLMTextFrame("Booking it now."))
            calls = [FunctionCallFromLLM("book_appointment", "t9", {"day": "Friday"}, frame.context)]
            await self.run_function_calls(calls)
        await self.push_frame(LLMFullResponseEndFrame())


def agent(llm=None, tools=(BOOK, CHECK)):
    context = LLMContext(
        messages=[{"role": "system", "content": "You book appointments."}],
        tools=ToolsSchema(standard_tools=list(tools)),
    )
    return ReplayAgent(llm=llm or FakeLLM(), context=context)


CASE = parse(
    TestCase,
    {
        "schema_version": 1,
        "test_id": "t",
        "mode": "transcript",
        "origin": {"call_id": "c", "rule": "required_first", "event_seq": 4},
        "started_at": "2026-12-22T10:00:00+05:00",
        "history": [
            {"type": "turn", "speaker": "agent", "text": "Clinic, how can I help?"},
            {"type": "tool_call", "id": "a1", "name": "check_availability", "arguments": {}},
            {"type": "tool_result", "call_id": "a1", "ok": True, "content": "{}"},
        ],
        "caller_lines": ["Friday at 3, please."],
        "expect": [{"check": "tool_not_called", "tool": "book_appointment"}],
    },
)


async def test_the_model_gets_the_conversation_and_its_step_is_recorded_not_run():
    llm = FakeLLM()
    seen = await TranscriptDriver().run(CASE, lambda inputs, started: agent(llm))
    assert seen.error is None and seen.said == "Booking it now."
    assert [(c.name, c.arguments) for c in seen.tool_calls] == [("book_appointment", {"day": "Friday"})]
    assert llm.ran == []  # the agent's own book_appointment never ran
    roles = [m["role"] for m in llm.seen]
    assert roles == ["system", "assistant", "assistant", "tool", "user"]
    assert llm.seen[2]["tool_calls"][0]["function"]["name"] == "check_availability"
    assert llm.seen[-1]["content"] == "Friday at 3, please."


@pytest.mark.parametrize(("behaviour", "words"), [("error", "quota exceeded"), ("hang", "no answer")])
async def test_a_model_that_fails_could_not_run(behaviour, words):
    seen = await TranscriptDriver(timeout=0.5).run(CASE, lambda i, s: agent(FakeLLM(behaviour)))
    assert seen.error is not None and words in seen.error


def test_what_would_make_the_replay_meaningless_is_found_first():
    driver = TranscriptDriver()
    assert driver.blockers(CASE, lambda i, s: agent()) == []
    assert "no tool named book_appointment" in driver.blockers(CASE, lambda i, s: agent(tools=[CHECK]))[0]
    assert "not a voiceregress ReplayAgent" in driver.blockers(CASE, lambda i, s: object())[0]
    assert "could not be built" in driver.blockers(CASE, lambda i, s: 1 / 0)[0]


def test_the_driver_is_chosen_by_the_configuration():
    from voiceregress.cli.config import Config
    from voiceregress.cli.main import build_driver

    config = Config(
        folder=None,
        target="x:y",
        recogniser=None,
        driver="pipecat",
        store=None,
        tests=None,
        timeout=9.0,
        rules=(),
        redact=None,
    )
    built = build_driver(config, "transcript", {})
    assert isinstance(built, TranscriptDriver) and built._timeout == 9.0


def test_it_never_runs_in_a_real_event_loop_forever():
    seen = asyncio.run(TranscriptDriver(timeout=0.5).run(CASE, lambda i, s: agent(FakeLLM("hang"))))
    assert seen.error is not None


async def test_tool_calls_from_an_extension_are_recorded_and_never_run():
    """Pipecat 1.19: an extension's calls go past run_function_calls; they must not reach the real tool either."""
    extensions = pytest.importorskip("pipecat.services.base_llm_extension")
    if not hasattr(extensions.BaseLLMExtension, "run_function_calls"):
        pytest.skip("extensions cannot call tools in this Pipecat version (1.17)")

    class Delegate(extensions.BaseLLMExtension):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, LLMContextFrame):
                calls = [FunctionCallFromLLM("book_appointment", "x1", {"day": "Monday"}, frame.context)]
                await self.run_function_calls(calls)

    llm = FakeLLM()
    llm.add_extension(Delegate())
    seen = await TranscriptDriver(timeout=3).run(CASE, lambda i, s: agent(llm))
    await asyncio.sleep(0.2)
    assert llm.ran == []
    assert "x1" in [c.id for c in seen.tool_calls]


async def test_a_later_step_goes_on_from_what_the_agent_already_did():
    done = [
        {"type": "turn", "speaker": "agent", "text": "Let me look."},
        {"type": "tool_call", "id": "b1", "name": "check_availability", "arguments": {"day": "Friday"}},
        {"type": "tool_call", "id": "b2", "name": "check_availability", "arguments": {"day": "Monday"}},
        {"type": "tool_result", "call_id": "b2", "ok": True, "content": "Monday: 10:00"},
        {"type": "tool_result", "call_id": "b1", "ok": True, "content": "Friday: 16:00"},
    ]
    later = parse(TestCase, {**CASE.model_dump(mode="json", exclude_none=True), "already_done": done})
    llm = FakeLLM()
    await TranscriptDriver().run(later, lambda inputs, started: agent(llm))
    assert [m["role"] for m in llm.seen][-5:] == ["user", "assistant", "assistant", "tool", "tool"]
    assert [c["id"] for c in llm.seen[-3]["tool_calls"]] == ["b1", "b2"]
    assert [(m["tool_call_id"], m["content"]) for m in llm.seen[-2:]] == [
        ("b2", "Monday: 10:00"),
        ("b1", "Friday: 16:00"),
    ]


async def test_a_note_is_sent_in_its_role():
    note = {"type": "note", "role": "system", "text": "The caller is quiet."}
    later = parse(TestCase, {**CASE.model_dump(mode="json", exclude_none=True), "already_done": [note]})
    llm = FakeLLM()
    await TranscriptDriver().run(later, lambda inputs, started: agent(llm))
    assert llm.seen[-1] == {"role": "system", "content": "The caller is quiet."}


class FakeGeminiLLM(FakeLLM):
    def get_llm_adapter(self):
        from pipecat.adapters.llm.services.gemini_adapter import GeminiLLMAdapter

        return GeminiLLMAdapter()


async def test_recorded_signatures_go_back_to_gemini():
    from pipecat.processors.aggregators.llm_context import LLMSpecificMessage

    signed = CASE.model_dump(mode="json", exclude_none=True)
    signed["history"][0]["signature"] = "AnRleHQ="
    signed["history"][1]["signature"] = "AWNhbGw="
    llm = FakeGeminiLLM()
    await TranscriptDriver().run(parse(TestCase, signed), lambda inputs, started: agent(llm))
    sent = [m.message for m in llm.seen if isinstance(m, LLMSpecificMessage)]
    assert sent == [
        {"type": "thought_signature", "signature": b"\x02text", "bookmark": {"text": "Clinic, how can I help?"}},
        {"type": "thought_signature", "signature": b"\x01call", "bookmark": {"function_call": "a1"}},
    ]


async def test_signatures_go_only_to_a_gemini_model():
    from pipecat.processors.aggregators.llm_context import LLMSpecificMessage

    signed = CASE.model_dump(mode="json", exclude_none=True)
    signed["history"][1]["signature"] = "AWNhbGw="
    llm = FakeLLM()  # not Gemini: Pipecat would log every Google-only message as incompatible
    await TranscriptDriver().run(parse(TestCase, signed), lambda inputs, started: agent(llm))
    assert not [m for m in llm.seen if isinstance(m, LLMSpecificMessage)]
