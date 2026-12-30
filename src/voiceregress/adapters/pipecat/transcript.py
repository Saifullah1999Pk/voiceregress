"""Transcript replay on Pipecat: what the agent's own model decides, given the words that were heard.

The target returns a ``ReplayAgent``: the agent's model service and its starting context (system messages and tools).
The conversation up to the failure and the caller's next lines are added to that context, and the model takes one
step in a pipeline of three processors. Pipecat services hand every tool call to ``run_function_calls`` before they
end their reply; on this copy of the service that method only records the calls, and so do the two later steps an
extension's calls take in Pipecat 1.19, so no tool code runs (ADR-03).
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    FunctionCallFromLLM,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext, LLMSpecificMessage
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import LLMService

from voiceregress.schema.cases import (
    ArgumentSaidCheck,
    HeardCheck,
    HeardNumberCheck,
    Note,
    NotSaidCheck,
    TestCase,
    ToolCall,
    ToolCalledCheck,
    ToolResult,
    Turn,
    replay_steps,
)
from voiceregress.schema.contracts import Observation, Target


@dataclass
class ReplayAgent:
    """What a Pipecat project's target returns: a new model service, and the context a call starts with."""

    llm: LLMService
    context: LLMContext


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def _tools(context: LLMContext) -> dict[str, set[str]]:
    schemas = getattr(context.tools, "standard_tools", None) or []
    return {s.name: set(s.properties or {}) for s in schemas}


def _messages(case: TestCase) -> list[dict[str, Any]]:
    """The test's conversation in the OpenAI message format Pipecat's context uses, as it holds a batch of tool calls:
    one assistant message per call, each followed by its result. Pipecat's Gemini adapter merges them itself, and puts
    a thought signature only on the last part of a model message, so a batch in one message lost all but the last."""
    messages: list[dict[str, Any]] = []
    for step in replay_steps(case):
        if isinstance(step, Turn):
            messages.append({"role": "user" if step.speaker == "caller" else "assistant", "content": step.text})
        elif isinstance(step, Note):
            messages.append({"role": step.role, "content": step.text})
        elif isinstance(step, ToolCall):
            call = {
                "id": step.id,
                "type": "function",
                "function": {"name": step.name, "arguments": json.dumps(step.arguments)},
            }
            messages.append({"role": "assistant", "tool_calls": [call]})
        elif isinstance(step, ToolResult):
            result = {"role": "tool", "tool_call_id": step.call_id, "content": step.content}
            messages.insert(_after_its_call(messages, step.call_id), result)
    return messages


def _after_its_call(messages: list[dict[str, Any]], call_id: str) -> int:
    """Where a result goes: right after its call, if the call is in the batch of calls and results just before it;
    otherwise at the end (nothing the agent said is moved)."""
    at = len(messages)
    while at > 0 and (messages[at - 1]["role"] == "tool" or "tool_calls" in messages[at - 1]):
        at -= 1
        if any(c["id"] == call_id for c in messages[at].get("tool_calls", [])):
            return at + 1
    return len(messages)


def _speaks_gemini(llm: Any) -> bool:
    """Signatures are Google's: another model's adapter would log each one as incompatible."""
    try:
        return "Gemini" in type(llm.get_llm_adapter()).__name__
    except Exception:
        return False


def _signatures(case: TestCase) -> list[LLMSpecificMessage]:
    """The steps' recorded Gemini thought signatures, as Pipecat's Gemini adapter takes them: it puts each back on what
    its bookmark names (a tool call's id, or a reply's text), on the last part of a model message, which is why each
    call is a message of its own (``_messages``). Without them Gemini is in another state (ADR-10)."""
    found = []
    for step in replay_steps(case):
        if not isinstance(step, Turn | ToolCall) or not step.signature:
            continue
        signature = base64.b64decode(step.signature)  # the schema checked it is base64
        bookmark = {"function_call": step.id} if isinstance(step, ToolCall) else {"text": step.text}
        message = {"type": "thought_signature", "signature": signature, "bookmark": bookmark}
        found.append(LLMSpecificMessage(llm="google", message=message))
    return found


class _Errors(FrameProcessor):
    """Before the model: a model's errors travel upstream, so they are caught here."""

    def __init__(self) -> None:
        super().__init__()
        self.errors: list[str] = []
        self.exceptions: list[BaseException | None] = []  # what Pipecat says caused each error, if it says
        self.done = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and direction == FrameDirection.UPSTREAM:
            self.errors.append(str(frame.error)[:300])
            self.exceptions.append(getattr(frame, "exception", None))
            self.done.set()
        await self.push_frame(frame, direction)


class _Reply(FrameProcessor):
    """After the model: its words, until the end of its reply."""

    def __init__(self, done: asyncio.Event, errors: list[str], exceptions: list[BaseException | None]) -> None:
        super().__init__()
        self.words: list[str] = []
        self.done = done
        self.errors, self.exceptions = errors, exceptions

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame):  # no service sends errors downstream today; one that did is still an error
            self.errors.append(str(frame.error)[:300])
            self.exceptions.append(None)  # whatever its cause, it stays an error
            self.done.set()
        elif isinstance(frame, LLMTextFrame):
            self.words.append(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.done.set()
        await self.push_frame(frame, direction)


# A tool call's arguments that are not a JSON object, kept as the model wrote them under this key, so a test sees the
# call and a check on its arguments fails (Milestone 15).
NOT_AN_OBJECT = "(arguments not a JSON object)"


def _arguments(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    return dict(value) if isinstance(value, dict) else {NOT_AN_OBJECT: json.dumps(value)}


def _parsed(raw: str) -> dict[str, Any]:
    if not raw.strip():
        return {}  # Pipecat reads no arguments as {}
    return _raw_arguments(raw) or json.loads(raw)


Noted = dict[str, str]  # a streamed tool call: id, name, arguments as written
_REPLY = -1  # the index under which a reply's own notes are kept: whether its calls wait for a stop, and its stop
Noter = Callable[[Any, Callable[[int], Noted]], None]


def _note_openai(chunk: Any, note: Callable[[int], Noted]) -> None:
    """Pipecat's OpenAI-style services drop a call whose arguments are not valid JSON, and read only the first call of
    a chunk (Milestone 15)."""
    for choice in getattr(chunk, "choices", None) or []:
        if finish := getattr(choice, "finish_reason", None):
            note(_REPLY)["stop"] = finish
        for delta in getattr(choice.delta, "tool_calls", None) or []:
            call = note(delta.index)
            call["id"] = delta.id or call["id"]
            if delta.function is not None:
                call["name"] += delta.function.name or ""
                call["arguments"] += delta.function.arguments or ""


def _note_anthropic(event: Any, note: Callable[[int], Noted]) -> None:
    """Pipecat's Anthropic service keeps only the last tool_use block of a reply (Milestone 16), and runs a reply's
    calls only when it stops for them ("tool_use"; the review)."""
    kind = getattr(event, "type", None)
    if kind == "message_delta" and getattr(event.delta, "stop_reason", None):
        note(_REPLY)["stop"] = event.delta.stop_reason
    if kind == "content_block_start" and getattr(event.content_block, "type", None) == "tool_use":
        call = note(event.index)
        call["id"], call["name"] = event.content_block.id, event.content_block.name
    elif kind == "content_block_delta" and isinstance(getattr(event.delta, "partial_json", None), str):
        note(event.index)["arguments"] += event.delta.partial_json


def _note_bedrock(event: Any, note: Callable[[int], Noted]) -> None:
    """Pipecat's AWS Bedrock service drops a call whose arguments are not valid JSON; it only logs it (Milestone 18)."""
    if not isinstance(event, dict):
        return
    if (message_stop := event.get("messageStop")) is not None:
        note(_REPLY)["stop"] = message_stop.get("stopReason") or ""
    elif (stop := event.get("contentBlockStop")) is not None:
        if "contentBlockIndex" in stop:
            note(stop["contentBlockIndex"])["ended"] = "yes"  # Pipecat takes a call only here (the review)
    elif start := (event.get("contentBlockStart") or {}).get("start", {}).get("toolUse"):
        call = note(event["contentBlockStart"]["contentBlockIndex"])
        call["id"], call["name"] = start.get("toolUseId", ""), start.get("name", "")
    elif isinstance(
        piece := (event.get("contentBlockDelta") or {}).get("delta", {}).get("toolUse", {}).get("input"), str
    ):
        note(event["contentBlockDelta"]["contentBlockIndex"])["arguments"] += piece


def _conversing(
    original: Callable[..., Any], streamed: dict[tuple[int, int], Noted], replies: Any, offers_tools: bool
) -> Any:
    """Bedrock's ``_create_converse_stream(client, request_params)``: its response's ``stream`` is noted. When the
    agent offers no tools, Pipecat offers a placeholder and runs none of the reply's calls; nor are they seen."""

    async def noted(client: Any, request_params: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        response = await original(client, request_params, *args, **kwargs)
        reply = next(replies)
        streamed[(reply, _REPLY)] = {"waits": "", "stop": "", "ignored": "" if offers_tools else "yes", "ends": "yes"}
        return {**response, "stream": _Streamed(response["stream"], _note_bedrock, streamed, reply)}

    return noted


class _Streamed:
    """The model's stream as it reaches the agent's Pipecat service, with the tool calls in it noted by ``noter``."""

    def __init__(self, stream: Any, noter: Noter, calls: dict[tuple[int, int], Noted], reply: int) -> None:
        self._stream, self._noter, self._calls, self._reply = stream, noter, calls, reply

    def _note(self, index: int) -> Noted:
        return self._calls.setdefault((self._reply, index), {"id": "", "name": "", "arguments": ""})

    def __aiter__(self) -> Any:
        return self._noted()

    async def _noted(self) -> Any:
        inner = self._stream.__aiter__()
        try:
            async for chunk in inner:
                self._noter(chunk, self._note)
                yield chunk
        except Exception as exc:  # a stream that broke off, which Pipecat can swallow (Milestone 22's review)
            self._note(_REPLY)["broke"] = type(exc).__name__
            raise
        finally:
            if hasattr(inner, "aclose"):
                await inner.aclose()

    async def __aenter__(self) -> _Streamed:  # SambaNova opens its stream with "async with"
        if hasattr(self._stream, "__aenter__"):
            await self._stream.__aenter__()
        return self

    async def __aexit__(self, *exc: object) -> None:
        if hasattr(self._stream, "__aexit__"):
            await self._stream.__aexit__(*exc)

    def __getattr__(self, name: str) -> Any:  # close(), aclose(), response, ...: the stream's own
        return getattr(self._stream, name)


def _noting(
    original: Callable[..., Any], noter: Noter, streamed: dict[tuple[int, int], Noted], replies: Any, waits: bool
) -> Any:
    async def noted(*args: Any, **kwargs: Any) -> Any:
        reply = next(replies)
        streamed[(reply, _REPLY)] = {"waits": "yes" if waits else "", "stop": ""}
        return _Streamed(await original(*args, **kwargs), noter, streamed, reply)

    return noted


def _raw_arguments(raw: Any) -> dict[str, Any] | None:
    """The arguments as written, when they are no JSON object ("null", a list, or not JSON at all; the review: "null"
    was read as no arguments); None when they are one, or blank."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return None if isinstance(json.loads(raw), dict) else {NOT_AN_OBJECT: raw}
    except json.JSONDecodeError:
        return {NOT_AN_OBJECT: raw}


def _keeping_raw_arguments(llm: Any) -> None:
    """Pipecat's OpenAI Responses services replace invalid arguments with {}, and Google's interactions service with
    the call's first arguments, when they turn a streamed call into a tool call; keep them as written (Milestone 21)."""
    if callable(process := getattr(llm, "_process_function_calls", None)):  # OpenAI Responses (and Perplexity)

        def processed(context: Any, function_calls: dict[str, dict[str, str]]) -> Any:
            calls = process(context, function_calls)
            raw = {fc.get("call_id"): fc.get("arguments") for fc in function_calls.values()}  # by id (the review)
            for call in calls:
                if (kept := _raw_arguments(raw.get(call.tool_call_id))) is not None:
                    call.arguments = kept
            return calls

        llm._process_function_calls = processed
    if callable(convert := getattr(llm, "_function_call", None)):  # Google interactions

        def converted(context: Any, call: dict[str, Any]) -> Any:
            made = convert(context, call)
            if (kept := _raw_arguments(call.get("arguments"))) is not None:
                made.arguments = kept
            return made

        llm._function_call = converted


# Why a model's reply never finished, so it cannot be judged: what it was asking for is unknown (Milestone 22).
# Gemini's stops that are judged: a normal one, and a reply withheld (the caller got nothing then too). Every other,
# and any new one, never finished (the review: listing the unfinished ones let CONTINUATION and OTHER be judged).
_JUDGED_GEMINI = {
    "STOP",
    "FINISH_REASON_UNSPECIFIED",
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
}
_JUDGED_GEMINI |= {"LANGUAGE", "MODEL_ARMOR", "NO_IMAGE"}
# A reply cut off at a limit, as the streams of OpenAI-style services, Anthropic and Bedrock say it (the review).
_CUT_OFF = {"length", "max_tokens", "model_context_window_exceeded", "pause_turn"}
_FINISHED_INTERACTION = {"completed", "requires_action"}


def _noting_unfinished(llm: Any, unfinished: list[str]) -> Callable[[], None]:
    """Pipecat's Gemini service only logs a reply stopped for a malformed call or the token limit, and its interactions
    service one whose interaction ended incomplete or failed; note them. Returns a check for after the reply: an
    interaction whose stream gave events but never said how it ended (Milestone 23)."""
    interaction: dict[str, Any] = {"wrapped": False, "status": None}  # the last end's status
    if callable(finish := getattr(llm, "_handle_finish_reason", None)):  # Gemini

        def finished(reason: Any, *args: Any, **kwargs: Any) -> Any:
            name = getattr(reason, "name", str(reason))
            if name not in _JUDGED_GEMINI and not name.startswith("IMAGE_"):
                unfinished.append(f"the model stopped for {name}")
            return finish(reason, *args, **kwargs)

        llm._handle_finish_reason = finished
    if callable(handle := getattr(llm, "_handle_event", None)):  # Google interactions

        async def handled(event: Any, *args: Any, **kwargs: Any) -> Any:
            if getattr(event, "event_type", None) == "interaction.completed":
                # The SDK continues an interaction over several hops, each with an end: the last one counts (the
                # review; a middle hop ends "requires_continuation").
                interaction["status"] = getattr(getattr(event, "interaction", None), "status", None) or "unknown"
            return await handle(event, *args, **kwargs)

        llm._handle_event = handled
        interaction["wrapped"] = True

    def check() -> None:
        if not interaction["wrapped"]:
            return
        if interaction["status"] is None:  # also an empty stream (the review)
            unfinished.append("the interaction's stream ended without saying how it ended")
        elif interaction["status"] not in _FINISHED_INTERACTION:
            unfinished.append(f"the interaction ended {interaction['status']}")

    return check


class TranscriptDriver:
    def __init__(self, timeout: float = 45.0) -> None:
        self._timeout = timeout

    @property
    def mode(self) -> Literal["transcript", "audio"]:
        return "transcript"

    def blockers(self, case: TestCase, target: Target) -> list[str]:
        if case.mode != self.mode:
            return [f"{case.mode} replay is not supported by this driver"]
        try:
            agent = target(case.agent_inputs, case.started_at)
        except (Exception, SystemExit) as exc:
            return [f"the agent could not be built: {_reason(exc)}"]
        if not isinstance(agent, ReplayAgent):
            return [f"the target returned {type(agent).__name__}, not a voiceregress ReplayAgent"]
        if not isinstance(agent.llm, LLMService):
            return [f"the agent's model is {type(agent.llm).__name__}, not a Pipecat LLMService"]
        tools, found = _tools(agent.context), []
        # A check on a tool or an argument the agent lost would pass without testing anything.
        for expected in case.expect:
            if isinstance(expected, NotSaidCheck | HeardCheck | HeardNumberCheck):
                continue
            if expected.tool not in tools:
                found.append(f"the agent has no tool named {expected.tool}")
                continue
            named: set[str] = set()
            if isinstance(expected, ArgumentSaidCheck):
                named = {expected.argument}
            elif isinstance(expected, ToolCalledCheck):
                named = set(expected.arguments or {})
            found += [f"the tool {expected.tool} has no argument {a}" for a in sorted(named - tools[expected.tool])]
        return found

    async def run(self, case: TestCase, target: Target) -> Observation:
        try:
            agent = target(case.agent_inputs, case.started_at)
            asked: list[FunctionCallFromLLM] = []

            async def record(function_calls: Sequence[FunctionCallFromLLM]) -> None:
                asked.extend(function_calls)  # recorded, never run

            async def record_one(item: Any) -> None:
                asked.append(FunctionCallFromLLM(item.function_name, item.tool_call_id, item.arguments, item.context))

            agent.llm.run_function_calls = record
            if hasattr(agent.llm, "_run_function_calls_past_extensions"):  # Pipecat 1.19: where extensions' calls go
                agent.llm._run_function_calls_past_extensions = record
            agent.llm._run_function_call = record_one  # the last step of every path to a tool
            streamed: dict[tuple[int, int], Noted] = {}
            replies = iter(range(1_000_000))  # each reply's calls apart: a block's index restarts in each
            # OpenAI-style services run a reply's calls whatever it stopped for; Anthropic's only for "tool_use".
            wrapped = (("get_chat_completions", _note_openai, False), ("_create_message_stream", _note_anthropic, True))
            for method, noter, waits in wrapped:
                if callable(original := getattr(agent.llm, method, None)):  # OpenAI-style services; Anthropic's
                    setattr(agent.llm, method, _noting(original, noter, streamed, replies, waits))
            _keeping_raw_arguments(agent.llm)
            unfinished: list[str] = []
            check_unfinished = _noting_unfinished(agent.llm, unfinished)
            if callable(original := getattr(agent.llm, "_create_converse_stream", None)):  # AWS Bedrock
                agent.llm._create_converse_stream = _conversing(
                    original, streamed, replies, bool(_tools(agent.context))
                )
            signed = _signatures(case) if _speaks_gemini(agent.llm) else []
            messages: list[Any] = [*agent.context.get_messages(), *_messages(case), *signed]
            context = LLMContext(messages=messages, tools=agent.context.tools, tool_choice=agent.context.tool_choice)
            errors = _Errors()
            reply = _Reply(errors.done, errors.errors, errors.exceptions)
            task = PipelineTask(Pipeline([errors, agent.llm, reply]))
            runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
            try:
                await task.queue_frame(LLMContextFrame(context=context))
                try:
                    await asyncio.wait_for(errors.done.wait(), self._timeout)
                except TimeoutError:
                    return Observation(error=f"no answer from the model within {self._timeout:g} s")
            finally:
                await task.cancel()
                await asyncio.wait_for(runner, 10)
        except TimeoutError:
            return Observation(error="the replay's pipeline did not stop within 10 s")
        except Exception as exc:
            return Observation(error=_reason(exc))
        model = getattr(getattr(agent.llm, "_settings", None), "model", None)
        unique = {c.tool_call_id: c for c in asked}.values()  # a call may be recorded at two of its steps
        calls = [ToolCall(id=c.tool_call_id, name=c.function_name, arguments=_arguments(c.arguments)) for c in unique]
        streamed_raw = {c["id"]: c["arguments"] for (_, i), c in streamed.items() if i != _REPLY and c.get("id")}
        for n, c in enumerate(calls):  # a call Pipecat handed on reads "null" as no arguments: keep what was written
            if (kept := _raw_arguments(streamed_raw.get(c.id))) is not None:
                calls[n] = ToolCall(id=c.id, name=c.name, arguments=kept)
        handed = {c.id for c in calls}
        for (reply_n, index), call in sorted(streamed.items()):  # asked for, but Pipecat dropped it
            notes = streamed.get((reply_n, _REPLY), {})
            runs = (not notes.get("waits") or notes.get("stop") == "tool_use") and not notes.get("ignored")
            ended = not notes.get("ends") or call.get("ended")  # Bedrock: the call's block ended
            if index != _REPLY and runs and ended and call.get("name") and call["id"] not in handed:
                call_id = call["id"] or f"dropped-{reply_n}-{index}"
                calls.append(ToolCall(id=call_id, name=call["name"], arguments=_parsed(call["arguments"])))
                handed.add(call_id)
        # Pipecat's Anthropic service raises on a reply's last call whose arguments are not valid JSON. The model asked
        # for that call, and it is in ``calls`` as written: judged, not "could not run", which would be retried until
        # the model asked well (Milestone 17).
        # Told exactly: the error's JSON text is the last call of an Anthropic reply that stopped for its tools, the
        # very arguments Pipecat parsed. A stream broken mid-call (a proxy's error text) is an outage (the review).
        parsed: set[str] = set()
        for (reply_n, index), notes in streamed.items():
            if index == _REPLY and notes.get("waits") and notes.get("stop") == "tool_use":
                tools = [i for (r, i), c in streamed.items() if r == reply_n and i != _REPLY and c.get("name")]
                if tools:
                    parsed.add(streamed[(reply_n, max(tools))]["arguments"])
        asked_badly = bool(errors.exceptions) and all(
            isinstance(e, json.JSONDecodeError) and e.doc in parsed for e in errors.exceptions
        )
        if not errors.errors:  # an error says more than a missing end (it is why the stream stopped)
            check_unfinished()
        cut = sorted({n["stop"] for (_, i), n in streamed.items() if i == _REPLY and n.get("stop") in _CUT_OFF})
        unfinished += [f"the model stopped for {stop}" for stop in cut]
        broke = sorted({n["broke"] for (_, i), n in streamed.items() if i == _REPLY and n.get("broke")})
        unfinished += [f"the model's stream broke off ({name})" for name in broke]
        if unfinished:  # what the model was asking for is unknown: a reply with no call would be judged (Milestone 22)
            return Observation(
                error=f"the model's reply did not finish ({'; '.join(unfinished)}), so it cannot be judged", model=model
            )
        if errors.errors and not asked_badly:
            return Observation(error="; ".join(errors.errors), model=model)
        return Observation(said="".join(reply.words).strip(), tool_calls=tuple(calls), model=model)
