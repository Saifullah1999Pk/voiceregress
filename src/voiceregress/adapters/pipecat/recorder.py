"""Recording a live Pipecat call into a folder that ``voiceregress import`` reads.

    recorder = CallRecorder(Path("recordings"), agent_name="my-agent", agent_inputs={...})
    task = PipelineTask(pipeline, observers=[recorder])

An observer sees every frame without being in the pipeline, so the recorder cannot hold a frame up. Each time the
model's context passes, the messages it has not seen go to ``events.jsonl`` (as the LiveKit recorder writes them);
a speculative context (a guess at the caller's line, made before the turn ends) is not the call and is left out.
A message is known by the object Pipecat appended, counted each time it appears, so a trimmed context loses nothing and
a line said twice is written twice, also when it is the same object; a message put before ones already written is a
rewrite (a summary) and is left out; a context rebuilt from copies is matched by content. A tool's result is written
once it is no longer Pipecat's placeholder, marked failed if its handler raised or it was cancelled. A change of the
agent's tools is written, so ``import`` can say the record does not hold it. The caller's audio goes to
``caller.wav``. An ``EndFrame`` or ``CancelFrame`` marks the end; the last reply still drains after it, so the folder is
finished when Pipecat cleans up the observer (or by ``finish()``): the context is read once more then, but audio frames
still waiting in the observer's queue when Pipecat stops it are lost. Nothing is uploaded. Any error is logged and
written down, never raised."""

from __future__ import annotations

import base64
import json
import logging
import re
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    FunctionCallCancelFrame,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    InputAudioRawFrame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseStartFrame,
    LLMServiceMetadataFrame,
    TTSSpeakFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transports.base_output import BaseOutputTransport

from voiceregress.adapters.folder import CALLER_WAV
from voiceregress.adapters.folder_writer import FolderWriter, new_folder

NEIGHBOUR_SECS = 2.0  # speech this recent when a turn begins is that turn's (a strategy waiting for words)
GOES_ON_SECS = 0.25  # speech that goes on this long after the code's words ended is no longer theirs
# a held write: its items, the caller's message, its speech, its turn
Held = tuple[list[dict[str, Any]], dict[str, Any], list[float | None], list[float | None] | None]


def _is_request(data: FramePushed) -> bool:
    """A context going to the model: from the user's aggregator, or back up to the model after tool results. Not the
    assistant's aggregator passing it on downstream (an update for what follows). Unknown ends: taken as a request."""
    from pipecat.processors.aggregators.llm_response_universal import LLMUserAggregator
    from pipecat.services.llm_service import LLMService

    if data.direction == FrameDirection.UPSTREAM or isinstance(data.destination, LLMService):
        return True
    if isinstance(data.source, LLMUserAggregator):
        return True
    return data.source is None and data.destination is None


_SPEAKING = (
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InterruptionFrame,
)

logger = logging.getLogger("voiceregress.recorder")


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # OpenAI content parts
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _async_tool(content: Any) -> dict[str, Any] | None:
    """Pipecat's message for a tool that runs in the background (``async_tool``): its state and result."""
    if not isinstance(content, str) or "async_tool" not in content:
        return None
    try:
        payload = json.loads(content)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) and payload.get("type") == "async_tool" else None


def _placeholder(message: dict[str, Any]) -> bool:
    """A tool's result Pipecat has not filled in yet."""
    content = message.get("content")
    started = _async_tool(content)
    return content == "IN_PROGRESS" or (started is not None and started.get("status") == "running")


_STAND_IN = re.compile(r'^"The function `[^`]*` (failed and returned no result|is not currently available)\."$')


def _failed_text(text: str) -> bool:
    """Pipecat's own result for a call that did not work: cancelled (``CANCELLED``, ``CANCELLED: ...``), or its
    stand-in for a handler that raised or a function that is not there (1.17 and 1.19; also seen late, before the
    frame that says so)."""
    return text == "CANCELLED" or text.startswith("CANCELLED:") or _STAND_IN.match(text) is not None


def _same(message: Any) -> str:
    """A message's content, to know a copy of it."""
    return json.dumps(message, sort_keys=True, default=str)


def _tool_names(context: Any) -> set[str]:
    schemas = getattr(getattr(context, "tools", None), "standard_tools", None)
    return {str(getattr(s, "name", s)) for s in schemas} if isinstance(schemas, list) else set()


class CallRecorder(BaseObserver):
    def __init__(
        self,
        folder: Path,
        *,
        agent_name: str,
        agent_inputs: dict[str, Any] | None = None,
        agent_version: str | None = None,
        name: str = "call",
        _clock: Callable[[], float] | None = None,
    ) -> None:
        # every push, to see what the output transport plays (Milestone 33); all else is read once, at its first push
        super().__init__(observe_every_push=True)
        self.folder: Path | None = None
        self._writer: FolderWriter | None = None
        self._previous: list[Any] = []  # the call's context as it was at its last frame
        self._failed: set[str] = set()  # tool calls whose handler raised, or that were cancelled
        self._tools: set[str] | None = None
        self._pending: dict[str, tuple[dict[str, Any], float]] = {}  # tool_call_id: placeholder, when first seen
        self._context: Any = None
        self._items = 0
        self._wav: wave.Wave_write | None = None
        self._format: tuple[int, int] | None = None
        self._said: set[str] = set()
        self._finished = False
        self._clock = _clock or time.time
        # Milestone 27: speech not yet given to a message, as [began, ended or None]. The caller's from its voice
        # detection (the real speech) when the pipeline has it, else from its turns; the agent's from its output.
        self._vad: list[list[float | None]] = []
        self._turns: list[list[float | None]] = []
        self._agent: list[list[float | None]] = []
        self._cuts: list[float] = []  # when the caller cut in
        self._heard_vad = False
        self._turn_ended = float("-inf")  # the caller's last turn ended
        self._turn_began = float("-inf")  # the caller's last turn began
        # a write held while the caller's speech goes on (Pipecat writes its message before it says the turn ended):
        # the items, the caller's message, its speech, and its turn
        self._held: Held | None = None
        # Milestone 28: each context passing is a request to the model; what it writes was first in the context then
        self._requests = 0
        self._realtime = False  # a realtime model does not answer requests: nothing is numbered
        self._asked = False  # a request the model has not begun to answer
        self._starts: set[int] = set()  # answers begun (a broadcast's copy is the same answer)
        # the output transport plays the code's words outside the context; when they began; their words
        self._code_playing = False
        self._code_open: float | None = None
        self._code_text: list[str] = []
        self._code_contexts: list[str | None] = []  # the TTS contexts of the code's words being played
        self._code_ended: float | None = None  # their context ended while the agent still spoke
        self._code_cut = False
        self._spoke_after_code: float | None = None  # when the transport last said the agent spoke after them
        self._made_words: dict[str, list[str]] = {}  # each TTS context's words as the TTS made them
        self._code_words: list[str] = []  # what the agent's own code had spoken (TTSSpeakFrame), not yet in a message
        # an answer's tool calls are announced before they run: the request each announcement answered, and each call's
        self._announced: dict[int, int] = {}
        self._ran_from: dict[str, float] = {}  # when each tool call was announced, and when its result or cancel came
        self._ran_to: dict[str, float] = {}
        self._call_asked: dict[str, int] = {}
        try:
            self.folder = new_folder(Path(folder), name)
            self._writer = FolderWriter(
                self.folder,
                framework="pipecat",
                agent_name=agent_name,
                agent_inputs=agent_inputs,
                agent_version=agent_version,
            )
        except Exception as exc:
            logger.warning(f"voiceregress recorder: not recording: {type(exc).__name__}: {exc}")

    def _error(self, where: str, exc: BaseException) -> None:
        logger.warning(f"voiceregress recorder: {where}: {type(exc).__name__}: {exc}")
        if self._writer is not None:
            self._writer.note(f"{where}: {type(exc).__name__}: {exc}")

    def _once(self, text: str) -> None:
        if text not in self._said and self._writer is not None:
            self._said.add(text)
            self._writer.note(text)

    async def on_push_frame(self, data: FramePushed) -> None:
        if self._writer is None or self._finished:
            return
        frame = data.frame
        if not getattr(data, "first_push", True):
            try:
                self._playing(data)
            except Exception as exc:
                self._error(f"recording a {type(frame).__name__}", exc)
            return
        try:
            if isinstance(frame, LLMContextFrame):
                if not getattr(frame, "speculation", False):  # a guess at the caller's line, not the call
                    self._context_frame(frame.context, request=_is_request(data))
            elif isinstance(frame, FunctionCallResultFrame | FunctionCallCancelFrame):
                self._ran_to.setdefault(str(frame.tool_call_id), self._clock())  # its run ended (Milestone 31)
                if getattr(frame, "error", None):  # the context holds Pipecat's stand-in text: the call failed
                    self._failed.add(str(frame.tool_call_id))
            elif isinstance(frame, InputAudioRawFrame):
                self._audio(frame)
            elif isinstance(frame, _SPEAKING):
                self._speaking(frame)
            elif isinstance(frame, BotSpeakingFrame) and self._code_ended is not None:
                self._spoke_after_code = self._clock()  # audio played after the code's words ended, still then
            elif isinstance(frame, LLMFullResponseStartFrame):
                self._answer(frame)
            elif isinstance(frame, FunctionCallsStartedFrame):
                self._announce(frame)
            elif isinstance(frame, TTSSpeakFrame) and frame.text.strip():
                if getattr(frame, "append_to_context", True):  # else the words never reach a message
                    self._code_words.append(" ".join(frame.text.split()).lower())
            elif isinstance(frame, TTSStartedFrame) and not getattr(frame, "append_to_context", True):
                self._made_words.setdefault(str(getattr(frame, "context_id", None)), [])  # a context of the code's
            elif isinstance(frame, TTSTextFrame) and str(getattr(frame, "context_id", None)) in self._made_words:
                if frame.text.strip():  # its words as made, should it be cut before they play
                    self._made_words[str(frame.context_id)].append(frame.text.strip())
            elif isinstance(frame, LLMServiceMetadataFrame) and frame.is_realtime_service and not self._realtime:
                self._realtime = True
                self._once("the model is a realtime one: the record cannot say which of its answers each step was")
            elif isinstance(frame, EndFrame | CancelFrame):
                pass  # the call is ending; its last reply still drains behind this frame (see cleanup)
        except Exception as exc:
            self._error(f"recording a {type(frame).__name__}", exc)

    def _signature(self, message: Any) -> dict[str, Any] | None:
        """A Gemini thought signature, with what it belongs to (a tool call's id, or a reply's text); else None."""
        body = getattr(message, "message", None)
        if getattr(message, "llm", None) != "google" or not isinstance(body, dict):
            return None
        if body.get("type") != "thought_signature":
            return None
        raw = body.get("bookmark")
        bookmark: dict[str, Any] = raw if isinstance(raw, dict) else {}
        mark = {k: bookmark[k] for k in ("function_call", "text") if isinstance(bookmark.get(k), str)}
        signature = body.get("signature")
        if not mark or not isinstance(signature, bytes | str):
            return None  # one on audio, or of a shape not known here
        text = base64.b64encode(signature).decode() if isinstance(signature, bytes) else signature
        return self._item("thought_signature", signature=text, bookmark=mark)

    def _item(self, kind: str, at: float | None = None, **fields: Any) -> dict[str, Any]:
        self._items += 1
        return {"id": f"item_{self._items}", "type": kind, "created_at": at or self._clock(), **fields}

    def _result(self, call_id: str, output: Any, at: float | None = None, *, failed: bool = False) -> dict[str, Any]:
        text = output if isinstance(output, str) else json.dumps(output, default=str)
        failed = failed or call_id in self._failed or _failed_text(text)
        ran = {}
        if call_id in self._ran_from and call_id in self._ran_to:  # when the tool ran, for a barge-in replay
            ran = {"ran_started_at": self._ran_from[call_id], "ran_finished_at": self._ran_to[call_id]}
        return self._item("function_call_output", at, call_id=call_id, output=text, is_error=failed, **ran)

    def _items_of(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        role = message.get("role")
        if role == "tool":
            call_id = str(message.get("tool_call_id"))
            if _placeholder(message):
                self._pending[call_id] = (message, time.time())  # written when Pipecat fills it in
                return []
            return [self._result(call_id, message.get("content"))]
        if (finished := _async_tool(message.get("content"))) is not None:  # a background tool's result, later
            call_id = str(finished.get("tool_call_id"))
            if finished.get("status") == "running" or call_id not in self._pending:
                return []
            _, at = self._pending.pop(call_id)
            return [self._result(call_id, finished.get("result"), at)]
        items = []
        if text := _text(message.get("content")).strip():
            items.append(self._item("message", role=role, content=[text]))
        for call in message.get("tool_calls") or []:
            function = call.get("function", {})
            items.append(
                self._item(
                    "function_call",
                    call_id=str(call.get("id")),
                    name=function.get("name"),
                    arguments=function.get("arguments") or "{}",
                )
            )
        return items

    def _context_frame(self, context: Any, *, request: bool = False) -> None:
        """Writes the messages not seen before, and the tool results Pipecat has filled in since.

        The call's context is the first one seen; another model's (a second model in the pipeline) is left out. Each
        frame is matched, in order, against the frame before: a message is known if it is that frame's message, after
        the one known before it. So a trimmed context loses nothing, a line said twice is written twice (also the
        same object, such as a constant nudge), and a new message before known ones is a rewrite (a summary)."""
        assert self._writer is not None
        if self._context is not None and context is not self._context:
            self._once("another model's context passed the recorder (a second model in the pipeline?): left out")
            return
        self._context = context
        messages = list(context.get_messages())
        items: list[dict[str, Any]] = []
        if (tools := _tool_names(context)) != self._tools and self._tools is not None:
            added, removed = sorted(tools - self._tools), sorted(self._tools - tools)
            items.append(self._item("agent_config_update", tools_added=added, tools_removed=removed))
        self._tools = tools
        known, at = [False] * len(messages), 0
        for i, message in enumerate(messages):
            found = next((j for j in range(at, len(self._previous)) if self._previous[j] is message), None)
            if found is not None:
                known[i], at = True, found + 1
        copied = [False] * len(messages)
        if self._previous and messages and not any(known):  # rebuilt from copies (a reset, a deserialised context)
            at = 0
            for i, message in enumerate(messages):  # a leading run equal, in order, to the messages before
                found = next(
                    (j for j in range(at, len(self._previous)) if _same(self._previous[j]) == _same(message)), None
                )
                if found is None:
                    break
                copied[i], at = True, found + 1
            if any(copied):
                self._once(
                    "the model's context was rebuilt during the call: the copies of earlier messages were not "
                    "written again"
                )
        self._previous = messages
        last_known = max((i for i, k in enumerate(known) if k), default=-1)
        for i, message in enumerate(messages):
            if known[i]:
                call_id = str(message.get("tool_call_id")) if isinstance(message, dict) else ""
                if call_id in self._pending and self._pending[call_id][0] is message and not _placeholder(message):
                    _, first = self._pending.pop(call_id)  # filled in place: written once, where it first appeared
                    items.append(self._result(call_id, message.get("content"), first))
                continue
            if copied[i]:
                continue
            if not isinstance(message, dict):
                if (signed := self._signature(message)) is not None:
                    items.append(signed)  # Gemini's state for a step: a replay without it is another state (ADR-10)
                continue
            if i < last_known:
                self._once("the model's context was summarised or rewritten during the call: the rewrite was left out")
                continue
            items += self._items_of(message)
        calls = [str(i.get("call_id")) for i in items if i.get("type") == "function_call"]
        if not self._realtime and any(self._call_asked.get(c, self._requests) != self._requests for c in calls):
            self._realtime = True  # its number would say it answered a later request than the one it did
            self._once("a tool call reached the context after a later request: which answer each step was is not known")
        # what is written now is first read by the model at the next request: this one, if it goes to the model
        if not self._realtime:
            for item in items:
                if not self._spoken_by_code(item):
                    item["seen_at"] = self._requests + 1
        if any(i.get("type") == "message" and i.get("role") == "user" for i in items):
            self._code_words.clear()  # the caller spoke again: a filler not in a message by now was cut before a word
        if request:
            self._requests += 1
            self._asked = True
        self._write_held()
        try:
            held = self._speaking_times(items)
        except Exception as exc:  # the messages matter more than their times
            self._error("giving the messages their speaking times", exc)
            held = None
        if held is not None:
            self._held = held
        elif items:
            self._writer.write(items)

    def _speaking(self, frame: Any) -> None:
        """Pipecat's speaking frames, each possibly twice (a broadcast goes both ways): a start while one is open, or a
        stop with none open, is a copy."""
        now = self._clock()
        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._heard_vad = True
            if not (self._vad and self._vad[-1][1] is None):
                self._vad.append([frame.timestamp - frame.start_secs, None])  # when the speech began
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            ended = frame.timestamp - frame.stop_secs  # when it ended, not when that was decided
            if self._held is not None and self._held[2][1] is None and self._held[2] is not self._held[3]:
                self._held[2][1] = ended  # the speech of a line already given to its message, waiting for this
                self._write_held()
            elif self._vad and self._vad[-1][1] is None:
                self._vad[-1][1] = ended
        elif isinstance(frame, UserStartedSpeakingFrame):
            if not (self._turns and self._turns[-1][1] is None):
                # this turn's speech is what is still going on, or just ended (a strategy that waits for words);
                # older speech opened no turn (a backchannel, noise, speech while muted), or ended one with no message
                self._vad = [
                    span
                    for span in self._vad
                    if span[1] is None or ((span[0] or 0.0) >= self._turn_ended and span[1] >= now - NEIGHBOUR_SECS)
                ]
                self._turns = [[now, None]]
                self._turn_began = now
        elif isinstance(frame, UserStoppedSpeakingFrame):
            if self._turns and self._turns[-1][1] is None:
                self._turns[-1][1] = now
                self._turn_ended = now
            # a line held for its turn is written now; one held for its speech's end waits for that (or, if it never
            # comes, the next write or the call's end gives it the turn's)
            if self._held is not None and (self._held[2][1] is not None or self._held[2] is self._held[3]):
                self._write_held()
        elif isinstance(frame, BotStartedSpeakingFrame):
            if self._code_open is None and not (self._agent and self._agent[-1][1] is None) and self._code_playing:
                self._code_open = now  # what plays is the code's words outside the context, no message's
            elif self._code_open is None and not (self._agent and self._agent[-1][1] is None):
                # speech that began before the caller's last turn was a reply with no message (cut before its words
                # reached the context): not this one (its cuts come before this speech, so they never mark it)
                self._agent = [span for span in self._agent if (span[0] or 0.0) >= self._turn_began]
                self._agent.append([now, None])
        elif isinstance(frame, BotStoppedSpeakingFrame):
            if self._code_open is not None and self._code_ended is not None:
                ended = self._code_ended
                went_on = self._spoke_after_code is not None and self._spoke_after_code - ended > GOES_ON_SECS
                self._said_by_code(ended)  # the code's words ended there, also when the transport stops only later
                if went_on:  # the agent went on (audio with no TTS context): no longer the code's, the agent's
                    self._agent.append([ended, now])
            elif self._code_open is not None:
                self._said_by_code(now)
            elif self._agent and self._agent[-1][1] is None:
                self._agent[-1][1] = now
        elif isinstance(frame, InterruptionFrame):
            self._cuts.append(now)
            self._code_playing = False  # what was queued is dropped; what plays next says whose it is
            if self._code_open is not None:
                self._code_cut = True

    def _answer(self, frame: Any) -> None:
        """The model begins an answer. One with no request since the last: the model answers on its own (a model whose
        service talks to it without new contexts), so which answer each step was is not known from here on."""
        if getattr(frame, "broadcast_sibling_id", None) in self._starts:
            return
        self._starts.add(frame.id)
        if not self._asked and not self._realtime:
            self._realtime = True
            self._once("the model answered without a request: the record cannot say which answer each step was")
        self._asked = False

    def _announce(self, frame: Any) -> None:
        """Tool calls of the answer to the latest request. A second announcement for one request: the model answered
        twice with no request between, or its service announces an answer's calls one by one (OpenAI Live and Soniox do
        both): which answer each step was is not known from here on."""
        if frame.id in self._announced or getattr(frame, "broadcast_sibling_id", None) in self._announced:
            return  # a broadcast's copy names the same calls
        # one with no answer begun since the request: the model went on alone (Live and Soniox begin only spoken ones)
        if (self._asked or self._requests in self._announced.values()) and not self._realtime:
            self._realtime = True
            self._once("the model answered without a request: the record cannot say which answer each step was")
        self._announced[frame.id] = self._requests
        for call in getattr(frame, "function_calls", None) or []:
            self._call_asked[str(call.tool_call_id)] = self._requests
            self._ran_from.setdefault(str(call.tool_call_id), self._clock())  # its run began

    def _spoken_by_code(self, item: dict[str, Any]) -> bool:
        """Words the agent's own code had spoken (a filler said with TTSSpeakFrame): no answer of the model's."""
        if item.get("type") != "message" or item.get("role") != "assistant":
            return False
        said = " ".join(" ".join(item.get("content") or []).split()).lower()
        for n, words in enumerate(self._code_words):
            if said and (said == words or words.startswith(said)):  # a filler cut short keeps its first words
                del self._code_words[n]
                return True
        return False

    def _write_held(self) -> None:
        """The held write: the speech's end if it came, else the turn's (when the turn ended first)."""
        if self._held is None or self._writer is None:
            return
        items, message, span, turn = self._held
        self._held = None
        end = span[1] if span[1] is not None else (turn[1] if turn is not None else None)
        if end is not None:
            message["metrics"]["stopped_speaking_at"] = end
        self._writer.write(items)

    def _speaking_times(self, items: list[dict[str, Any]]) -> Held | None:
        """Gives the caller's and the agent's messages being written the speech that began before them, as LiveKit's
        message metrics: the first start and the last end (a turn still under way: its start only). The agent's is
        marked cut off when the caller cut in while it spoke. Two messages of one speaker in one write: which speech
        was whose is not known, so neither has times. Returns the caller's message and turn when the write must wait
        for the turn's end (a pipeline with no voice detection)."""
        held = None
        for role in ("user", "assistant"):
            mine = [i for i in items if i.get("type") == "message" and i.get("role") == role]
            if not mine:
                continue
            if role == "user":
                spans = self._vad if self._heard_vad else self._turns
                self._vad, self._turns = [], [span for span in self._turns if span[1] is None]
                cuts: list[float] = []
            else:
                spans, self._agent = self._agent, []
                cuts, self._cuts = self._cuts, []
            if len(mine) != 1 or not spans:
                continue
            first, last = spans[0][0], spans[-1][1]
            metrics: dict[str, float] = {"started_speaking_at": float(first or 0.0)}
            if last is not None:
                metrics["stopped_speaking_at"] = last
            mine[0]["metrics"] = metrics
            if role == "user" and last is None:  # the speech goes on: wait for its end, or the turn's
                turn = self._turns[-1] if self._turns and self._turns[-1][1] is None else None
                held = (items, mine[0], spans[-1], turn)
            if any(
                start is not None and start <= cut and (stop is None or cut <= stop)
                for cut in cuts
                for start, stop in spans
            ):
                mine[0]["interrupted"] = True
        return held

    def _audio(self, frame: InputAudioRawFrame) -> None:
        assert self._writer is not None and self.folder is not None
        shape = (frame.sample_rate, frame.num_channels)
        if self._format is None:
            self._wav = wave.open(str(self.folder / CALLER_WAV), "wb")  # noqa: SIM115 - open for the whole call
            self._wav.setnchannels(frame.num_channels)
            self._wav.setsampwidth(2)
            self._wav.setframerate(frame.sample_rate)
            self._format = shape
            self._writer.meta["audio_started_at"] = time.time()
            self._writer.save()  # so the audio is found if the process stops mid-call
        if shape != self._format:
            self._once(f"the caller's audio changed from {self._format} to {shape} (rate, channels): not kept after")
            return
        if self._wav is not None:
            self._wav.writeframes(frame.audio)  # the header is patched on every write

    def _context_once_more(self) -> None:
        assert self._writer is not None
        self._context_frame(self._context)
        for call_id, (message, at) in self._pending.items():
            self._once(f"the result of tool call {call_id} never arrived: it is kept as Pipecat's placeholder")
            self._writer.write([self._result(call_id, message.get("content"), at, failed=True)])
        self._pending.clear()

    def _playing(self, data: FramePushed) -> None:
        """What the output transport plays, in its order (a frame it passes on is not its first push there): a TTS
        context says whether its words go in the context, and its words come as they are played."""
        frame = data.frame
        if not isinstance(frame, TTSStartedFrame | TTSStoppedFrame | TTSTextFrame):
            return
        if not isinstance(data.source, BaseOutputTransport) or data.direction != FrameDirection.DOWNSTREAM:
            return
        now = self._clock()
        if isinstance(frame, TTSStartedFrame):
            code = not getattr(frame, "append_to_context", True)
            if code:
                self._code_contexts.append(getattr(frame, "context_id", None))
                self._code_ended = None
            elif self._code_open is not None:  # the reply begins while the code's words were playing: split there
                self._said_by_code(now)
                self._agent.append([now, None])
            self._code_playing = code
            if self._code_open is None and code:
                self._code_text = []
        elif isinstance(frame, TTSStoppedFrame):
            if self._code_playing:
                self._code_playing, self._code_ended = False, now
        elif self._code_playing and frame.text.strip():
            self._code_text.append(frame.text.strip())

    def _said_by_code(self, stopped: float | None) -> None:
        """Writes the code's words outside the context, with when they were spoken."""
        assert self._code_open is not None and self._writer is not None
        started, self._code_open = self._code_open, None
        text = " ".join(" ".join(self._code_text).split())
        if not text:  # cut before its words were played (a TTS without word times passes them at the audio's end)
            text = " ".join(" ".join(w for c in self._code_contexts for w in self._made_words.get(str(c), [])).split())
        for context in self._code_contexts:
            self._made_words.pop(str(context), None)
        cut = self._code_cut or None
        self._code_text, self._code_contexts, self._code_ended, self._code_cut = [], [], None, False
        self._spoke_after_code = None
        item = self._item("code_speech", started, text=text, started_at=started, stopped_at=stopped, interrupted=cut)
        self._writer.write([item])

    async def cleanup(self) -> None:
        """Pipecat calls this once the pipeline has stopped: the last reply is in the context by now."""
        await super().cleanup()  # type: ignore[no-untyped-call]  # Pipecat's method has no hints
        await self.finish()

    async def finish(self) -> None:
        """The end of the call: the context's last messages, then the audio closed and the folder marked finished.
        Called once; later calls do nothing."""
        if self._writer is None or self._finished:
            return
        try:
            self._write_held()
            if self._code_open is not None:
                self._said_by_code(None)  # still speaking at the end
        except Exception as exc:
            self._error("writing the last caller line", exc)
        if self._context is not None:
            try:
                self._context_once_more()
            except Exception as exc:
                self._error("reading the context at the end", exc)
        self._finished = True
        if self._wav is not None:
            try:
                self._wav.close()
            except Exception as exc:
                self._error("closing the audio", exc)
        self._writer.meta["finished"] = True
        try:
            self._writer.save()
        except Exception as exc:
            self._error("finishing", exc)
