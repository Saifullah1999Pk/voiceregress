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
        self.seen, self.context = frame.context.get_messages(), frame.context
        if self.behaviour == "hang":
            return
        await self.push_frame(LLMFullResponseStartFrame())
        if self.behaviour == "error":
            await self.push_error("quota exceeded")
        elif self.behaviour == "error_down":
            from pipecat.frames.frames import ErrorFrame

            await self.push_frame(ErrorFrame("bad request"))
        elif self.behaviour in ("direct", "twice", "tools_only"):
            from pipecat.services.llm_service import FunctionCallRunnerItem

            call = FunctionCallFromLLM("book_appointment", "t9", {"day": "Friday"}, frame.context)
            if self.behaviour == "twice":
                await self.run_function_calls([call])
            if self.behaviour == "tools_only":
                await self.run_function_calls([call])
            else:  # the last step of every path to a tool, called straight
                item = FunctionCallRunnerItem(
                    registry_item=self._functions["book_appointment"],
                    function_name="book_appointment",
                    tool_call_id="t9",
                    arguments={"day": "Friday"},
                    context=frame.context,
                )
                await self._run_function_call(item)
        elif self.behaviour == "spaces":
            await self.push_frame(LLMTextFrame("  Booking it now.  "))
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
    # as Pipecat's own context holds a batch: one message per call, each followed by its result
    assert [m["role"] for m in llm.seen][-5:] == ["assistant", "assistant", "tool", "assistant", "tool"]
    assert [[c["id"] for c in m["tool_calls"]] for m in (llm.seen[-4], llm.seen[-2])] == [["b1"], ["b2"]]
    assert [(m["tool_call_id"], m["content"]) for m in (llm.seen[-3], llm.seen[-1])] == [
        ("b1", "Friday: 16:00"),
        ("b2", "Monday: 10:00"),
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


def case_with(**fields):
    return CASE.model_copy(update=fields)


async def test_the_last_step_to_a_tool_never_runs_it_when_called_straight():
    llm = FakeLLM("direct")
    seen = await TranscriptDriver().run(CASE, lambda i, s: agent(llm))
    assert llm.ran == [] and [c.name for c in seen.tool_calls] == ["book_appointment"]


async def test_a_call_recorded_at_two_of_its_steps_counts_once():
    seen = await TranscriptDriver().run(CASE, lambda i, s: agent(FakeLLM("twice")))
    assert [c.id for c in seen.tool_calls] == ["t9"]


async def test_a_reply_that_is_only_tool_calls_ends_the_step():
    seen = await TranscriptDriver(timeout=2).run(CASE, lambda i, s: agent(FakeLLM("tools_only")))
    assert seen.error is None and seen.said == "" and [c.name for c in seen.tool_calls] == ["book_appointment"]


async def test_an_error_sent_downstream_could_not_run():
    seen = await TranscriptDriver(timeout=2).run(CASE, lambda i, s: agent(FakeLLM("error_down")))
    assert seen.error is not None and "bad request" in seen.error


async def test_what_the_model_said_is_trimmed_and_its_name_kept():
    from types import SimpleNamespace

    llm = FakeLLM("spaces")
    llm._settings = SimpleNamespace(model="gemini-flash")
    seen = await TranscriptDriver().run(CASE, lambda i, s: agent(llm))
    assert (seen.said, seen.model) == ("Booking it now.", "gemini-flash")


async def test_the_model_gets_the_agents_tools_and_tool_choice_and_json_arguments():
    import json

    llm = FakeLLM()
    built = agent(llm)
    built.context.set_tool_choice("required")
    history = [*CASE.history]
    history[1] = history[1].model_copy(update={"arguments": {"day": "Friday"}})
    await TranscriptDriver().run(case_with(history=history), lambda i, s: built)
    assert llm.context.tools is built.context.tools and llm.context.tool_choice == "required"
    assert json.loads(llm.seen[2]["tool_calls"][0]["function"]["arguments"]) == {"day": "Friday"}


async def test_an_agent_that_cannot_be_built_at_run_time_could_not_run():
    def broken(inputs, started):
        raise RuntimeError("no key")

    seen = await TranscriptDriver().run(CASE, broken)
    assert seen.error is not None and "no key" in seen.error


def test_a_replay_that_would_test_nothing_is_found_first():
    driver = TranscriptDriver()
    audio = CASE.model_copy(update={"mode": "audio"})
    assert "audio replay is not supported" in driver.blockers(audio, lambda i, s: agent())[0]
    assert "not a Pipecat LLMService" in driver.blockers(CASE, lambda i, s: ReplayAgent(object(), agent().context))[0]
    said = case_with(
        expect=[{"check": "argument_said", "tool": "book_appointment", "argument": "time", "unit": "minutes"}]
    )
    assert driver.blockers(parse(TestCase, said.model_dump()), lambda i, s: agent()) == [
        "the tool book_appointment has no argument time"
    ]
    called = case_with(expect=[{"check": "tool_called", "tool": "book_appointment", "arguments": {"time": "3pm"}}])
    assert driver.blockers(parse(TestCase, called.model_dump()), lambda i, s: agent()) == [
        "the tool book_appointment has no argument time"
    ]


def test_what_pipecat_sends_gemini_keeps_each_signature_and_the_note_in_place():
    """Pipecat's Gemini adapter puts a signature on the last part of a model message: a batch merged into one message
    lost all but the last; and a note mid-call goes to Gemini in place, as on the call."""
    from pipecat.adapters.services.gemini_adapter import GeminiLLMAdapter

    from voiceregress.adapters.pipecat.transcript import _messages, _signatures

    done = [
        {"type": "tool_call", "id": "b1", "name": "check_availability", "arguments": {}, "signature": "UkVBTA=="},
        {"type": "tool_call", "id": "b2", "name": "check_availability", "arguments": {}},
        {"type": "tool_result", "call_id": "b1", "ok": True, "content": "a"},
        {"type": "tool_result", "call_id": "b2", "ok": True, "content": "b"},
        {"type": "note", "role": "developer", "text": "The caller is quiet."},
    ]
    case = parse(TestCase, {**CASE.model_dump(mode="json", exclude_none=True), "already_done": done})
    messages = [{"role": "system", "content": "You book."}, *_messages(case), *_signatures(case)]
    sent = GeminiLLMAdapter()._from_universal_context_messages(messages).messages
    parts = [(p.function_call.id, p.thought_signature) for m in sent for p in m.parts if p.function_call]
    assert dict(parts)["b1"] == b"REAL"
    assert sent[-1].role == "user" and "The caller is quiet." in sent[-1].parts[0].text


def test_a_result_stays_after_what_the_agent_said_between_it_and_its_call():
    from voiceregress.adapters.pipecat.transcript import _messages

    done = [
        {"type": "tool_call", "id": "b1", "name": "check_availability", "arguments": {}},
        {"type": "turn", "speaker": "agent", "text": "One moment."},
        {"type": "tool_result", "call_id": "b1", "ok": True, "content": "a"},
    ]
    case = parse(TestCase, {**CASE.model_dump(mode="json", exclude_none=True), "already_done": done})
    assert [m["role"] for m in _messages(case)][-3:] == ["assistant", "assistant", "tool"]
    assert _messages(case)[-2]["content"] == "One moment."


# Milestone 15: a tool call Pipecat dropped because its arguments were not valid JSON is "could not run", not a pass.
def _chunk(**delta):
    from openai.types.chat import ChatCompletionChunk

    choice = {"index": 0, "delta": delta, "finish_reason": None}
    return ChatCompletionChunk.model_validate(
        {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "fake", "choices": [choice]}
    )


def _openai_asking(arguments):
    """A real Pipecat OpenAI service whose stream asks for book_appointment with these arguments."""
    from pipecat.services.openai.llm import OpenAILLMService

    class Asking(OpenAILLMService):
        async def get_chat_completions(self, context):
            async def stream():
                call = {"index": 0, "id": "t1", "type": "function", "function": {"name": "book_appointment"}}
                yield _chunk(role="assistant", tool_calls=[{**call, "function": {**call["function"], "arguments": ""}}])
                yield _chunk(tool_calls=[{"index": 0, "function": {"arguments": arguments}}])

            return stream()

    return Asking(api_key="none", settings=Asking.Settings(model="fake"))


async def test_a_tool_call_pipecat_dropped_for_its_arguments_could_not_run():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_openai_asking('{"day": "Fri')))
    assert seen.error is not None, seen  # before Milestone 15: no error, no call, and tool_not_called passed
    assert "not valid JSON" in seen.error and '{"day": "Fri' in seen.error


async def test_a_tool_call_with_valid_arguments_from_the_same_service_is_seen():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_openai_asking('{"day": "Friday"}')))
    assert seen.error is None
    assert [(c.name, c.arguments) for c in seen.tool_calls] == [("book_appointment", {"day": "Friday"})]


async def test_only_the_replay_whose_call_was_dropped_could_not_run():
    driver = TranscriptDriver(timeout=5)
    bad, good = await asyncio.gather(
        driver.run(CASE, lambda i, s: agent(_openai_asking('{"day": "Fri'))),
        driver.run(CASE, lambda i, s: agent(_openai_asking('{"day": "Friday"}'))),
    )
    assert bad.error is not None and good.error is None and len(good.tool_calls) == 1


class _BedrockDropping(FakeLLM):
    """Logs as Pipecat's AWS Bedrock service does when it drops a call (pipecat/services/aws/llm.py)."""

    async def process_frame(self, frame, direction):
        if isinstance(frame, LLMContextFrame):
            from loguru import logger

            logger.patch(lambda r: r.update(name="pipecat.services.aws.llm")).error(
                'Failed to parse tool arguments: {"day": '
            )
        await super().process_frame(frame, direction)


def test_aws_bedrocks_message_is_the_one_pipecat_logs():
    import importlib.util
    from pathlib import Path

    source = Path(importlib.util.find_spec("pipecat.services.aws.llm").origin).read_text(encoding="utf-8")
    assert 'logger.error(f"Failed to parse tool arguments: {json_accumulator}")' in source


async def test_a_tool_call_aws_bedrock_dropped_could_not_run():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_BedrockDropping("text")))
    assert seen.error is not None and "not valid JSON" in seen.error


async def test_no_log_sink_is_left_after_a_replay():
    from loguru import logger

    before = len(logger._core.handlers)
    await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_openai_asking('{"day": "Fri')))
    await TranscriptDriver(timeout=0.5).run(CASE, lambda i, s: agent(FakeLLM("hang")))
    assert len(logger._core.handlers) == before
