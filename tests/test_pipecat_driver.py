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

from voiceregress.adapters.pipecat.transcript import NOT_AN_OBJECT, ReplayAgent, TranscriptDriver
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


# Milestone 15: a tool call Pipecat dropped (arguments not valid JSON, a second call in one chunk) is seen by its name,
# with what the model wrote, so tool_not_called fails as it should. Changed after the review from "could not run",
# which was retried until the model asked well, and which watched a log that other services share.
def _chunk(**delta):
    from openai.types.chat import ChatCompletionChunk

    choice = {"index": 0, "delta": delta, "finish_reason": None}
    return ChatCompletionChunk.model_validate(
        {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "fake", "choices": [choice]}
    )


def _call(index, call_id, name, arguments=""):
    return {"index": index, "id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def _openai_streaming(*chunks, service=None):
    """A real Pipecat OpenAI-style service whose model streams these chunks."""
    from pipecat.services.openai.llm import OpenAILLMService

    base = service or OpenAILLMService

    class Streaming(base):
        closed = entered = exited = False

        async def get_chat_completions(self, context):
            owner = self

            class Stream:
                def __aiter__(self):
                    async def chunks_():
                        for chunk in chunks:
                            yield chunk

                    return chunks_()

                async def close(self):
                    owner.closed = True

                async def __aenter__(self):  # as openai's AsyncStream: SambaNova opens it with "async with"
                    owner.entered = True
                    return self

                async def __aexit__(self, *exc):
                    owner.exited = True

            return Stream()

    return Streaming(api_key="none", settings=Streaming.Settings(model="fake"))


def _asking(arguments):
    return _openai_streaming(
        _chunk(role="assistant", tool_calls=[_call(0, "t1", "book_appointment")]),
        _chunk(tool_calls=[{"index": 0, "function": {"arguments": arguments}}]),
    )


def _calls(seen):
    return [(c.name, c.arguments) for c in seen.tool_calls]


async def test_a_tool_call_pipecat_dropped_for_its_arguments_is_seen_and_fails_tool_not_called():
    from voiceregress.evaluation.checks import judge

    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_asking('{"day": "Fri')))
    assert seen.error is None
    assert _calls(seen) == [("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'})]  # before: [] and a pass
    assert judge(CASE, seen)  # tool_not_called book_appointment fails


async def test_a_tool_call_with_valid_arguments_is_seen_once():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_asking('{"day": "Friday"}')))
    assert seen.error is None and _calls(seen) == [("book_appointment", {"day": "Friday"})]


@pytest.mark.parametrize(
    ("arguments", "kept"), [('"x"', '"x"'), ("5", "5"), ('[["day", "Friday"]]', '[["day", "Friday"]]')]
)
async def test_arguments_that_are_json_but_no_object_are_kept_as_written(arguments, kept):
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_asking(arguments)))
    assert seen.error is None and _calls(seen) == [("book_appointment", {NOT_AN_OBJECT: kept})]


async def test_a_second_call_in_one_chunk_is_seen():
    llm = _openai_streaming(
        _chunk(
            role="assistant",
            tool_calls=[_call(0, "t1", "check_availability", "{}"), _call(1, "t2", "book_appointment", "{}")],
        )
    )
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert sorted(name for name, _ in _calls(seen)) == ["book_appointment", "check_availability"]


async def test_a_call_sambanova_skipped_for_empty_arguments_is_seen():
    from pipecat.services.sambanova.llm import SambaNovaLLMService

    llm = _openai_streaming(
        _chunk(role="assistant", tool_calls=[_call(0, "t1", "book_appointment")]), service=SambaNovaLLMService
    )
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert _calls(seen) == [("book_appointment", {})]
    assert llm.entered and llm.exited  # the stream's own "async with" still runs


async def test_the_models_stream_is_still_closed():
    llm = _asking('{"day": "Friday"}')
    await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert llm.closed


async def test_replays_at_the_same_time_keep_their_own_calls():
    driver = TranscriptDriver(timeout=5)
    bad, good = await asyncio.gather(
        driver.run(CASE, lambda i, s: agent(_asking('{"day": "Fri'))),
        driver.run(CASE, lambda i, s: agent(_asking('{"day": "Friday"}'))),
    )
    assert _calls(bad) == [("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'})]
    assert _calls(good) == [("book_appointment", {"day": "Friday"})]


# Milestone 16: Pipecat's Anthropic service keeps only the last tool_use block of a reply; every block is seen, when
# the reply stops for its tools, as Pipecat runs them only then (the review; the first tests had one delta per block).
def _anthropic_events(*blocks, stop="tool_use"):
    """SDK events: ("tool", id, name, [argument pieces]), ("text", words), ("thinking", words), ("server", id, name)."""
    from anthropic.types.beta import (
        BetaRawContentBlockDeltaEvent,
        BetaRawContentBlockStartEvent,
        BetaRawContentBlockStopEvent,
        BetaRawMessageDeltaEvent,
    )

    def start(index, block):
        return BetaRawContentBlockStartEvent.model_validate(
            {"type": "content_block_start", "index": index, "content_block": block}
        )

    def delta(index, body):
        return BetaRawContentBlockDeltaEvent.model_validate(
            {"type": "content_block_delta", "index": index, "delta": body}
        )

    events = []
    for index, (kind, *rest) in enumerate(blocks):
        if kind == "tool":
            call_id, name, pieces = rest
            events.append(start(index, {"type": "tool_use", "id": call_id, "name": name, "input": {}}))
            events += [delta(index, {"type": "input_json_delta", "partial_json": piece}) for piece in ["", *pieces]]
        elif kind == "server":
            call_id, name = rest
            events.append(start(index, {"type": "server_tool_use", "id": call_id, "name": name, "input": {}}))
        elif kind == "text":
            events.append(start(index, {"type": "text", "text": ""}))
            events.append(delta(index, {"type": "text_delta", "text": rest[0]}))
        else:
            events.append(start(index, {"type": "thinking", "thinking": "", "signature": ""}))
            events.append(delta(index, {"type": "thinking_delta", "thinking": rest[0]}))
        events.append(BetaRawContentBlockStopEvent.model_validate({"type": "content_block_stop", "index": index}))
    if stop is not None:
        body = {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}}
        events.append(BetaRawMessageDeltaEvent.model_validate({**body, "usage": {"output_tokens": 9}}))
    return events


def _anthropic_streaming(*blocks, stop="tool_use", **settings):
    """A real Pipecat Anthropic service whose client streams these blocks (Pipecat's own _create_message_stream)."""
    from pipecat.services.anthropic.llm import AnthropicLLMService

    llm = AnthropicLLMService(api_key="none", settings=AnthropicLLMService.Settings(model="fake"), **settings)
    events, asked = _anthropic_events(*blocks, stop=stop), []

    async def create(**params):
        asked.append(params)
        if settings.get("retry_on_timeout") and len(asked) == 1:
            await asyncio.sleep(30)  # the first request times out; Pipecat asks again

        async def stream():
            for event in events:
                yield event

        return stream()

    llm._client.beta.messages.create = create
    llm.asked = asked
    return llm


BOOK_FRIDAY = ("tool", "t1", "book_appointment", ['{"day": ', '"Friday"}'])
CHECK_CALL = ("tool", "t2", "check_availability", ["{}"])


async def test_every_tool_call_of_an_anthropic_reply_is_seen():
    from voiceregress.evaluation.checks import judge

    seen = await TranscriptDriver(timeout=5).run(
        CASE, lambda i, s: agent(_anthropic_streaming(BOOK_FRIDAY, CHECK_CALL))
    )
    assert seen.error is None
    assert sorted(_calls(seen)) == [("book_appointment", {"day": "Friday"}), ("check_availability", {})]
    assert judge(CASE, seen)  # tool_not_called book_appointment fails; before, only check_availability was seen


async def test_one_tool_call_of_an_anthropic_reply_is_seen_once():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_anthropic_streaming(BOOK_FRIDAY)))
    assert seen.error is None and _calls(seen) == [("book_appointment", {"day": "Friday"})]


@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "end_turn", None])
async def test_tool_calls_of_a_reply_that_did_not_stop_for_them_are_not_seen(stop):
    # Pipecat runs an Anthropic reply's calls only when it stops for its tools (the review).
    llm = _anthropic_streaming(BOOK_FRIDAY, ("tool", "t2", "check_availability", ['{"da']), stop=stop)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.tool_calls == ()


async def test_words_thinking_and_server_tools_around_the_calls_change_nothing():
    llm = _anthropic_streaming(
        ("thinking", "The caller wants Friday."),
        ("server", "s1", "web_search"),
        ("text", "Let me check."),
        BOOK_FRIDAY,
        CHECK_CALL,
    )
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None and seen.said == "Let me check."
    assert sorted(_calls(seen)) == [("book_appointment", {"day": "Friday"}), ("check_availability", {})]


async def test_pipecats_retry_after_a_timeout_reads_the_reply_once():
    llm = _anthropic_streaming(BOOK_FRIDAY, CHECK_CALL, retry_on_timeout=True, retry_timeout_secs=0.2)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert len(llm.asked) == 2  # Pipecat asked twice
    assert sorted(_calls(seen)) == [("book_appointment", {"day": "Friday"}), ("check_availability", {})]


async def test_a_stream_cut_off_by_the_time_limit_is_closed():
    from pipecat.services.openai.llm import OpenAILLMService

    closed = []

    class Hanging(OpenAILLMService):
        async def get_chat_completions(self, context):
            class Stream:
                def __aiter__(self):
                    async def chunks():
                        try:
                            yield _chunk(role="assistant", content="One moment")
                            await asyncio.sleep(30)
                        finally:
                            closed.append(True)

                    return chunks()

            return Stream()

    llm = Hanging(api_key="none", settings=Hanging.Settings(model="fake"))
    seen = await TranscriptDriver(timeout=0.5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None and closed == [True]


# Milestone 17: an Anthropic reply's last call with invalid arguments makes Pipecat raise; the replay judges the call
# instead of "could not run", which was retried until the model asked well.
async def test_an_invalid_last_anthropic_call_is_seen_and_judged():
    from voiceregress.evaluation.checks import judge

    llm = _anthropic_streaming(CHECK_CALL, ("tool", "t1", "book_appointment", ['{"day": "Fri']))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None, seen.error  # before: "could not run", and retried
    assert sorted(_calls(seen)) == [
        ("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'}),
        ("check_availability", {}),
    ]
    assert judge(CASE, seen)


async def test_a_parse_failure_with_no_invalid_call_streamed_is_still_an_error():
    class Raising(FakeLLM):
        async def process_frame(self, frame, direction):
            if isinstance(frame, LLMContextFrame):
                import json as json_

                try:
                    json_.loads("{")
                except json_.JSONDecodeError as exc:
                    await self.push_error(error_msg=f"Unknown error occurred: {exc}", exception=exc)
                return
            await super().process_frame(frame, direction)

    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(Raising()))
    assert seen.error is not None


async def test_a_call_asked_badly_with_another_error_is_still_an_error():
    class BadAndFailing(FakeLLM):
        async def process_frame(self, frame, direction):
            if isinstance(frame, LLMContextFrame):
                await self.run_function_calls([FunctionCallFromLLM("book_appointment", "t9", "x", frame.context)])
                await self.push_error(error_msg="quota exceeded", exception=RuntimeError("quota exceeded"))
                return
            await super().process_frame(frame, direction)

    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(BadAndFailing()))
    assert seen.error is not None and "quota" in seen.error


async def test_an_openai_stream_broken_mid_call_is_still_an_error():
    # A proxy's error text in the stream makes the SDK raise a JSONDecodeError while a call is half streamed: that is
    # an outage, not the model's answer (the review).
    import json as json_

    from pipecat.services.openai.llm import OpenAILLMService

    class Broken(OpenAILLMService):
        async def get_chat_completions(self, context):
            class Stream:
                def __aiter__(self):
                    async def chunks():
                        yield _chunk(role="assistant", tool_calls=[_call(0, "t1", "book_appointment", '{"day": "Fri')])
                        raise json_.JSONDecodeError("Expecting value", "upstream proxy error", 0)

                    return chunks()

            return Stream()

    seen = await TranscriptDriver(timeout=5).run(
        CASE, lambda i, s: agent(Broken(api_key="none", settings=Broken.Settings(model="fake")))
    )
    assert seen.error is not None


def _anthropic_then(after, *blocks):
    """The real Anthropic service, its reply streamed, then ``after`` (an extra error) pushed."""
    llm = _anthropic_streaming(*blocks)
    process = llm._process_context

    async def processing(context):
        await process(context)
        await after(llm)

    llm._process_context = processing
    return llm


INVALID_BOOK = ("tool", "t1", "book_appointment", ['{"day": "Fri'])


async def test_an_invalid_last_call_beside_another_error_is_still_an_error():
    async def quota(llm):
        await llm.push_error(error_msg="quota exceeded", exception=RuntimeError("quota exceeded"))

    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_anthropic_then(quota, INVALID_BOOK)))
    assert seen.error is not None and "quota" in seen.error


async def test_an_invalid_last_call_beside_an_error_sent_downstream_is_still_an_error():
    from pipecat.frames.frames import ErrorFrame

    async def downstream(llm):
        await llm.push_frame(ErrorFrame("bad request"))

    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_anthropic_then(downstream, INVALID_BOOK)))
    assert seen.error is not None


async def test_the_words_before_an_invalid_last_call_are_kept():
    llm = _anthropic_streaming(("text", "Booking it now."), INVALID_BOOK)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None and seen.said == "Booking it now."


# Milestone 18: Pipecat's AWS Bedrock service drops a call whose arguments are not valid JSON (it only logs it).
def _bedrock_streaming(*blocks, caching=False, stop="tool_use"):
    """A real Pipecat Bedrock service whose model streams these blocks: (id, name, [argument pieces]) for a call,
    ("text", words), ("reasoning", words), or ("cut", id, name, [pieces]): a call the stream times out in."""
    from botocore.exceptions import ReadTimeoutError
    from pipecat.services.aws.llm import AWSBedrockLLMService

    events = []
    for index, block in enumerate(blocks):
        if block[0] in ("text", "reasoning"):
            body = {"text": block[1]} if block[0] == "text" else {"reasoningContent": {"text": block[1]}}
            events.append({"contentBlockDelta": {"contentBlockIndex": index, "delta": body}})
            events.append({"contentBlockStop": {"contentBlockIndex": index}})
            continue
        cut, left_open = block[0] == "cut", block[0] == "open"
        call_id, name, pieces = block[1:] if cut or left_open else block
        start = {"contentBlockIndex": index, "start": {"toolUse": {"toolUseId": call_id, "name": name}}}
        events.append({"contentBlockStart": start})
        events += [
            {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"toolUse": {"input": piece}}}}
            for piece in pieces
        ]
        if cut:
            events.append(ReadTimeoutError(endpoint_url="bedrock"))
            break
        if left_open:  # the reply stops before this call's block ends
            continue
        events.append({"contentBlockStop": {"contentBlockIndex": index}})
    else:
        events.append({"messageStop": {"stopReason": stop}})

    class Streaming(AWSBedrockLLMService):
        requests: list = []

        async def _create_converse_stream(self, client, request_params):
            self.requests.append(request_params)

            async def stream():
                for event in events:
                    if isinstance(event, Exception):
                        raise event
                    yield event

            return {"stream": stream()}

    settings = Streaming.Settings(model="fake", enable_prompt_caching=caching)
    return Streaming(aws_access_key="none", aws_secret_key="none", aws_region="us-east-1", settings=settings)


async def test_a_call_bedrock_dropped_for_its_arguments_is_seen_and_fails_tool_not_called():
    from voiceregress.evaluation.checks import judge

    llm = _bedrock_streaming(("t1", "book_appointment", ['{"day": ', '"Fri']), ("t2", "check_availability", ["{}"]))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None, seen.error
    assert sorted(_calls(seen)) == [
        ("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'}),
        ("check_availability", {}),
    ]  # before: only check_availability, and a pass
    assert judge(CASE, seen)


async def test_a_valid_bedrock_call_is_seen_once():
    llm = _bedrock_streaming(("t1", "book_appointment", ['{"day": "Friday"}']))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None and _calls(seen) == [("book_appointment", {"day": "Friday"})]


async def test_the_calls_of_a_reply_bedrock_ignores_are_not_seen():
    # The conversation holds tool messages but the agent offers no tools: Pipecat sends its no_operation tool and
    # ignores every call of the reply.
    llm = _bedrock_streaming(("t1", "book_appointment", ['{"day": "Fri']), ("t2", "no_operation", ["{}"]))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm, tools=()))
    names = [t.get("toolSpec", {}).get("name") for t in llm.requests[0].get("toolConfig", {}).get("tools", [])]
    assert names == ["no_operation"] and seen.tool_calls == ()


@pytest.mark.parametrize("caching", [False, True])
async def test_the_calls_of_a_reply_bedrock_ignores_are_not_seen_also_with_prompt_caching(caching):
    # With prompt caching Pipecat adds a cache point to the placeholder's tool list (the review).
    llm = _bedrock_streaming(("t1", "book_appointment", ['{"day": "Friday"}']), caching=caching)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm, tools=()))
    assert seen.tool_calls == ()


async def test_a_real_tool_named_no_operation_is_seen():
    tool = FunctionSchema(name="no_operation", description="Nothing", properties={}, required=[])
    llm = _bedrock_streaming(("t1", "no_operation", ['{"x": ']))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm, tools=(tool,)))
    assert _calls(seen) == [("no_operation", {NOT_AN_OBJECT: '{"x": '})]


async def test_a_bedrock_call_cut_off_by_a_timeout_could_not_run():
    # Changed in Milestone 22 (its review): Pipecat swallows the timeout, so the reply was judged without the call cut
    # off; a stream that broke off is an outage, so the replay could not run.
    llm = _bedrock_streaming(("t1", "check_availability", ["{}"]), ("cut", "t2", "book_appointment", ['{"day": "Fri']))
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None and "ReadTimeoutError" in seen.error


async def test_words_and_reasoning_around_bedrock_calls_change_nothing():
    llm = _bedrock_streaming(
        ("reasoning", "Friday."),
        ("text", "Let me check."),
        ("t1", "book_appointment", ['{"day": "Fri']),
        ("t2", "check_availability", ["{}"]),
    )
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.said == "Let me check."
    assert sorted(_calls(seen)) == [("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'}), ("check_availability", {})]


# Milestone 21: OpenAI Responses and Google interactions replace invalid arguments with {} (or the first arguments).
def _responses_asking(arguments):
    """A real Pipecat OpenAI Responses (HTTP) service whose stream asks for book_appointment with these arguments."""
    from openai.types.responses import ResponseOutputItemAddedEvent, ResponseOutputItemDoneEvent
    from pipecat.services.openai.responses.llm import OpenAIResponsesHttpLLMService

    item = {"type": "function_call", "id": "fc1", "call_id": "t1", "name": "book_appointment", "status": "in_progress"}
    events = [
        ResponseOutputItemAddedEvent.model_validate(
            {
                "type": "response.output_item.added",
                "output_index": 0,
                "sequence_number": 1,
                "item": {**item, "arguments": ""},
            }
        ),
        ResponseOutputItemDoneEvent.model_validate(
            {
                "type": "response.output_item.done",
                "output_index": 0,
                "sequence_number": 2,
                "item": {**item, "arguments": arguments, "status": "completed"},
            }
        ),
    ]

    class Asking(OpenAIResponsesHttpLLMService):
        async def _create_stream(self, params):
            async def stream():
                for event in events:
                    yield event

            return stream()

    return Asking(api_key="none", settings=Asking.Settings(model="fake"))


async def test_a_responses_call_with_invalid_arguments_keeps_them_as_written():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_responses_asking('{"day": "Fri')))
    assert seen.error is None
    assert _calls(seen) == [("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'})]  # before: {}


async def test_a_responses_call_with_valid_arguments_is_unchanged():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_responses_asking('{"day": "Friday"}')))
    assert _calls(seen) == [("book_appointment", {"day": "Friday"})]


def _interactions(*events):
    """A real Pipecat Google interactions service whose stream gives these events (its own handling of them)."""
    from pipecat.services.google.interactions.llm import GoogleInteractionsLLMService

    class Streaming(GoogleInteractionsLLMService):
        async def _stream_events(self, request):
            for event in events:
                yield event

    return Streaming(api_key="none", settings=Streaming.Settings(model="fake"))


def _step(index, call_id, name, arguments, initial=None):
    from types import SimpleNamespace as NS

    return [
        NS(
            event_type="step.start",
            index=index,
            step=NS(type="function_call", id=call_id, name=name, arguments=initial),
        ),
        NS(event_type="step.delta", index=index, delta=NS(type="arguments_delta", arguments=arguments)),
        NS(event_type="step.stop", index=index),
    ]


def _completed(status="requires_action"):
    from types import SimpleNamespace as NS

    return NS(event_type="interaction.completed", interaction=NS(model="fake", status=status, usage=None))


@pytest.mark.parametrize(
    ("arguments", "initial", "kept"),
    [
        ('{"day": "Fri', None, {NOT_AN_OBJECT: '{"day": "Fri'}),  # before: the first arguments
        ('{"day": "Fri', {"day": "Mon"}, {NOT_AN_OBJECT: '{"day": "Fri'}),
        ('{"day": "Friday"}', None, {"day": "Friday"}),
        ("null", None, {NOT_AN_OBJECT: "null"}),  # the review: null was read as no arguments
    ],
)
async def test_a_google_interactions_call_keeps_its_arguments_as_written(arguments, initial, kept):
    llm = _interactions(*_step(0, "t1", "book_appointment", arguments, initial), _completed())
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is None and _calls(seen) == [("book_appointment", kept)]


@pytest.mark.parametrize(("arguments", "kept"), [("null", {NOT_AN_OBJECT: "null"}), ("   ", {})])
async def test_a_responses_call_with_null_or_blank_arguments(arguments, kept):
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_responses_asking(arguments)))
    assert _calls(seen) == [("book_appointment", kept)]


async def test_two_responses_calls_keep_their_own_arguments():
    from openai.types.responses import ResponseOutputItemAddedEvent, ResponseOutputItemDoneEvent
    from pipecat.services.openai.responses.llm import OpenAIResponsesHttpLLMService

    def item(n, name, arguments):
        return {
            "type": "function_call",
            "id": f"fc{n}",
            "call_id": f"t{n}",
            "name": name,
            "arguments": arguments,
            "status": "completed",
        }

    calls = [item(1, "check_availability", "{}"), item(2, "book_appointment", '{"day": "Fri')]
    events = []
    for n, done in enumerate(calls):
        events.append(
            ResponseOutputItemAddedEvent.model_validate(
                {
                    "type": "response.output_item.added",
                    "output_index": n,
                    "sequence_number": 2 * n,
                    "item": {**done, "arguments": "", "status": "in_progress"},
                }
            )
        )
        events.append(
            ResponseOutputItemDoneEvent.model_validate(
                {"type": "response.output_item.done", "output_index": n, "sequence_number": 2 * n + 1, "item": done}
            )
        )

    class Asking(OpenAIResponsesHttpLLMService):
        async def _create_stream(self, params):
            async def stream():
                for event in events:
                    yield event

            return stream()

    seen = await TranscriptDriver(timeout=5).run(
        CASE, lambda i, s: agent(Asking(api_key="none", settings=Asking.Settings(model="fake")))
    )
    assert sorted(_calls(seen)) == [("book_appointment", {NOT_AN_OBJECT: '{"day": "Fri'}), ("check_availability", {})]


async def test_an_openai_style_call_with_null_arguments_keeps_them_as_written():
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_asking("null")))
    assert _calls(seen) == [("book_appointment", {NOT_AN_OBJECT: "null"})]  # before: {}, no arguments


# Milestone 22: a reply the model never finished (Gemini's malformed call or token limit, an interaction that did not
# complete) is "could not run": Pipecat only logs it, and a reply with no call was judged.
def _gemini_ending(reason, words=""):
    """A real Pipecat Gemini service whose stream gives one chunk, with these words, stopping for ``reason``."""
    from google.genai.types import GenerateContentResponse
    from pipecat.services.google.llm import GoogleLLMService

    parts = [{"text": words}] if words else []
    chunk = GenerateContentResponse.model_validate(
        {"candidates": [{"content": {"role": "model", "parts": parts}, "finish_reason": reason}]}
    )

    class Ending(GoogleLLMService):
        async def _stream_response(self, context):
            yield chunk

    return Ending(api_key="none", settings=Ending.Settings(model="fake"))


@pytest.mark.parametrize("reason", ["MALFORMED_FUNCTION_CALL", "MAX_TOKENS", "UNEXPECTED_TOOL_CALL"])
async def test_a_gemini_reply_that_never_finished_could_not_run(reason):
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_gemini_ending(reason, "Let me")))
    assert seen.error is not None and reason in seen.error  # before: judged as "Let me", with no call


@pytest.mark.parametrize("reason", ["STOP", "SAFETY"])
async def test_a_gemini_reply_that_stopped_as_usual_is_judged(reason):
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_gemini_ending(reason, "Booking it now.")))
    assert seen.error is None and seen.said == "Booking it now."


@pytest.mark.parametrize(("status", "unfinished"), [("incomplete", True), ("failed", True), ("requires_action", False)])
async def test_an_interaction_that_did_not_complete_could_not_run(status, unfinished):
    from types import SimpleNamespace as NS

    events = [
        NS(
            event_type="step.start",
            index=0,
            step=NS(type="function_call", id="t1", name="book_appointment", arguments=None),
        ),
        NS(event_type="step.delta", index=0, delta=NS(type="arguments_delta", arguments='{"day": "Fri')),
        *([NS(event_type="step.stop", index=0)] if not unfinished else []),
        _completed(status),
    ]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert (seen.error is not None and status in seen.error) if unfinished else seen.error is None


@pytest.mark.parametrize(
    "reason", ["CONTINUATION", "MISSING_THOUGHT_SIGNATURE", "OTHER", "TOO_MANY_TOOL_CALLS", "MALFORMED_RESPONSE"]
)
async def test_a_gemini_reply_that_stopped_for_anything_unusual_could_not_run(reason):
    # The review: listing the unfinished reasons let every other, and any new one, be judged; now the judged are listed.
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_gemini_ending(reason, "Let me")))
    assert seen.error is not None and reason in seen.error


@pytest.mark.parametrize("reason", ["RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"])
async def test_a_gemini_reply_withheld_is_judged_as_what_the_caller_got(reason):
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_gemini_ending(reason, "Booking")))
    assert seen.error is None


async def test_a_completed_interaction_with_words_is_judged():
    from types import SimpleNamespace as NS

    events = [
        NS(event_type="step.start", index=0, step=NS(type="model_output", id="m1")),
        NS(event_type="step.delta", index=0, delta=NS(type="text", text="Booking it now.")),
        NS(event_type="step.stop", index=0),
        _completed("completed"),
    ]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert seen.error is None and seen.said == "Booking it now."


@pytest.mark.parametrize("stop", ["max_tokens", "model_context_window_exceeded", "pause_turn"])
async def test_an_anthropic_reply_cut_off_could_not_run(stop):
    # The review: the same false pass as Gemini's token limit, on Anthropic.
    llm = _anthropic_streaming(("text", "Let me"), ("tool", "t1", "book_appointment", ['{"day": "Fri']), stop=stop)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None and stop in seen.error


async def test_a_bedrock_reply_cut_off_could_not_run():
    llm = _bedrock_streaming(
        ("text", "Let me"), ("open", "t1", "book_appointment", ['{"day": "Fri']), stop="max_tokens"
    )
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None


async def test_a_bedrock_reply_stopped_at_the_token_limit_could_not_run():
    llm = _bedrock_streaming(("text", "Let me"), stop="max_tokens")
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None and "max_tokens" in seen.error


async def test_an_openai_reply_cut_off_at_the_length_limit_could_not_run():
    from openai.types.chat import ChatCompletionChunk

    end = ChatCompletionChunk.model_validate(
        {
            "id": "c",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "fake",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "length"}],
        }
    )
    llm = _openai_streaming(_chunk(role="assistant", content="Let me"), end)
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(llm))
    assert seen.error is not None and "length" in seen.error


# Milestone 23: an interaction whose stream stops before saying how it ended (no interaction.completed) was judged.
@pytest.mark.parametrize("open_call", [True, False])
async def test_an_interaction_whose_stream_never_says_it_ended_could_not_run(open_call):
    from types import SimpleNamespace as NS

    if open_call:
        events = [
            NS(
                event_type="step.start",
                index=0,
                step=NS(type="function_call", id="t1", name="book_appointment", arguments=None),
            ),
            NS(event_type="step.delta", index=0, delta=NS(type="arguments_delta", arguments='{"day": "Fri')),
        ]
    else:
        events = [
            NS(event_type="step.start", index=0, step=NS(type="model_output", id="m1")),
            NS(event_type="step.delta", index=0, delta=NS(type="text", text="Booking it")),
        ]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert seen.error is not None and "ended without saying" in seen.error


async def test_an_interaction_that_stopped_on_an_error_says_the_error():
    from types import SimpleNamespace as NS

    events = [
        NS(event_type="step.start", index=0, step=NS(type="model_output", id="m1")),
        NS(event_type="error", error=NS(message="quota exceeded")),
    ]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert seen.error is not None and "quota exceeded" in seen.error and "ended without" not in seen.error


@pytest.mark.parametrize("kind", ["empty", "status only", "step stopped"])
async def test_an_interaction_stream_with_no_end_could_not_run_however_it_stops(kind):
    # The review: an empty stream was judged as "said nothing"; status updates and a stopped step are no end either.
    from types import SimpleNamespace as NS

    events = {
        "empty": [],
        "status only": [
            NS(event_type="interaction.created"),
            NS(event_type="interaction.status_update", status="in_progress"),
        ],
        "step stopped": [
            NS(event_type="step.start", index=0, step=NS(type="model_output", id="m1")),
            NS(event_type="step.delta", index=0, delta=NS(type="text", text="Booking it")),
            NS(event_type="step.stop", index=0),
        ],
    }[kind]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert seen.error is not None and "ended without saying" in seen.error


async def test_a_continued_interaction_is_judged_by_its_last_end():
    # The review: the SDK continues an interaction over several hops, each ending; only the last says how it ended.
    from types import SimpleNamespace as NS

    def words(text):
        return [
            NS(event_type="step.start", index=0, step=NS(type="model_output", id="m1")),
            NS(event_type="step.delta", index=0, delta=NS(type="text", text=text)),
            NS(event_type="step.stop", index=0),
        ]

    events = [*words("Booking "), _completed("requires_continuation"), *words("it now."), _completed("completed")]
    seen = await TranscriptDriver(timeout=5).run(CASE, lambda i, s: agent(_interactions(*events)))
    assert seen.error is None, seen.error
