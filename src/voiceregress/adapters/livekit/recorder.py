"""Recording a live LiveKit call into a folder that ``voiceregress import`` reads.

    folder = await record(ctx, session, Path("recordings"), agent_name="my-agent", agent_inputs={...})

Call it after ``session.start(...)``. It writes ``recording.json`` at once, each conversation item and tool batch to
``events.jsonl`` as it happens (and what LiveKit puts in the history with no event, at the next event), the caller's
and the agent's audio to ``audio.ogg`` during the call (LiveKit's RecorderIO), and LiveKit's session report when the
job shuts down. Nothing is uploaded: LiveKit's own recording
option would also send the audio to LiveKit Cloud. Any error is logged and written down, never raised into the call.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from livekit.agents import llm
from livekit.agents.voice.recorder_io import RecorderIO

from voiceregress.adapters.folder import AUDIO
from voiceregress.adapters.folder_writer import FolderWriter, new_folder, write_json

logger = logging.getLogger("voiceregress.recorder")

# Rates LiveKit agents convert between: recognisers (8-16 kHz), speech (22.05-24 kHz), WebRTC (48 kHz).
WARM_RATES = (
    (48000, 16000),
    (16000, 48000),
    (24000, 48000),
    (48000, 24000),
    (44100, 48000),
    (22050, 48000),
    (8000, 16000),
)


def warm_up(proc: Any = None, *, _resampler: Any = None) -> bool:
    """Runs LiveKit's resampler once for each common pair of rates and each quality; True when it ran. ``proc`` is
    ignored, so a worker with no prewarm of its own can pass ``warm_up`` as it is; otherwise call it from that one.

    LiveKit's resampler (soxr, in its native library) sets up a cache on first use with no lock, and grows it the same
    way. Two threads doing that at once abort the whole process ("Assertion failed: LSX_FFT_BR == NULL"), as a call
    starts and several audio streams begin together. Call this once when the worker process starts (``prewarm``),
    before any call; ``record`` calls it too. A failure is logged, never raised."""
    try:
        from livekit import rtc

        make = _resampler or rtc.AudioResampler
        for quality in rtc.AudioResamplerQuality:  # speech recognisers' input uses HIGH, voice detection QUICK
            for source, target in WARM_RATES:
                resampler = make(source, target, num_channels=1, quality=quality)
                samples = source // 10  # 100 ms of silence
                resampler.push(rtc.AudioFrame(bytes(2 * samples), source, 1, samples))
                resampler.flush()
        return True
    except Exception as exc:
        logger.warning(f"voiceregress recorder: could not warm LiveKit's resampler: {type(exc).__name__}: {exc}")
        return False


def _item(item: Any) -> dict[str, Any]:
    """An item as LiveKit's session report writes it, so both files have one shape."""
    items: list[dict[str, Any]] = llm.ChatContext(items=[item]).to_dict(exclude_timestamp=False)["items"]
    return items[0]


def _key(item: Any) -> str:
    return str(getattr(item, "id", None) or f"object-{id(item)}")


def _current_agent(session: Any) -> Any:
    """The session's agent, or None: LiveKit raises while no agent is running (before start, after a failed start)."""
    try:
        return getattr(session, "current_agent", None)
    except Exception:
        return None


class _Recorder(FolderWriter):
    def __init__(self, folder: Path, session: Any, **about: Any) -> None:
        super().__init__(folder, framework="livekit", **about)
        self.audio: Any = None
        self._session = session
        self._noted: set[str] = set()  # ids of the agent's code's messages already written
        self._seen: set[str] = set()  # the history's items written (or that could not be)

    def error(self, where: str, exc: BaseException) -> None:
        logger.warning(f"voiceregress recorder: {where}: {type(exc).__name__}: {exc}")
        self.note(f"{where}: {type(exc).__name__}: {exc}")

    def write_items(self, items: Iterable[Any], where: str) -> None:
        """Each item on its own: one that cannot be written is noted, and the others still are."""
        lines = []
        for item in items:
            try:
                self._seen.add(_key(item))
                lines.append(_item(item))
            except Exception as exc:
                self.error(where, exc)
        if lines:
            try:
                self.write(lines)
            except Exception as exc:
                self.error(where, exc)

    def catch_up(self, coming: Iterable[Any] = ()) -> None:
        """What LiveKit put in the history with no event: a tool's late result (``<id>_final``, after an interruption
        or ``ctx.update()``) and changes of the agent's instructions or tools. Before an event's own items (``coming``),
        so that the file keeps the history's order even where the clock gives two items the same time."""
        try:
            skip = self._seen | {_key(item) for item in coming}
            new = [item for item in self._session.history.items if _key(item) not in skip]
        except Exception as exc:
            self.error("reading the session's history", exc)
            return
        self.write_items(new, "writing the session's history")

    def code_notes(self) -> None:
        """Messages the agent's code put in the agent's own conversation (``update_chat_ctx``: order-agent's nudge).
        LiveKit adds them to neither the session's history nor its events, so they are looked for here (ADR-10)."""
        agent = _current_agent(self._session)
        if agent is None:
            return
        try:
            new = [
                item
                for item in agent.chat_ctx.items
                if getattr(item, "type", None) == "message"
                and item.role in ("developer", "system")
                and item.id not in self._noted
                and not str(item.id).startswith("lk.")  # LiveKit's own instructions, re-made on every update
            ]
            if new:
                self.write_items(new, "writing the agent's own conversation")
                self._noted.update(item.id for item in new)
        except Exception as exc:
            self.error("reading the agent's own conversation", exc)

    def before_the_call(self) -> None:
        """What the agent's conversation holds when recording starts is not a note (its instructions): by id, not by
        time, since a coarse clock gives them the same time as the start."""
        agent = _current_agent(self._session)
        try:
            self._noted.update(item.id for item in getattr(getattr(agent, "chat_ctx", None), "items", []))
        except Exception as exc:
            self.error("reading the agent's own conversation", exc)

    def on_item(self, event: Any) -> None:
        self.code_notes()  # before the item: the agent's answer comes after the message it answers
        try:
            item = event.item
        except Exception as exc:
            self.error("writing a conversation item", exc)
        else:
            self.catch_up([item])
            self.write_items([item], "writing a conversation item")

    def signatures(self, calls: Iterable[Any]) -> list[dict[str, Any]]:
        """The Gemini thought signatures LiveKit's Google plugin kept for these calls (on the model, by call id, not
        public; also inside a model that wraps others). A replay without them is another state (ADR-10)."""
        agent = _current_agent(self._session)
        stores: list[dict[Any, Any]] = []
        found = [getattr(agent, "llm", None), getattr(self._session, "llm", None)]
        seen: set[int] = set()
        while found:
            model = found.pop()
            if model is None or id(model) in seen:
                continue
            seen.add(id(model))
            store = getattr(model, "_thought_signatures", None)
            if isinstance(store, dict):
                stores.append(store)
            for inner in ("models", "_llm_instances"):  # order-agent's HedgedLLM; LiveKit's FallbackAdapter
                if isinstance(getattr(model, inner, None), list):
                    found += getattr(model, inner)
        items = []
        for call in calls:
            for store in stores:
                signature = store.get(getattr(call, "call_id", None))
                if isinstance(signature, bytes):
                    items.append(
                        {
                            "type": "thought_signature",
                            "id": f"signature-{call.call_id}",
                            "created_at": getattr(call, "created_at", None),
                            "signature": base64.b64encode(signature).decode(),
                            "bookmark": {"function_call": call.call_id},
                        }
                    )
                    break
        return items

    def on_tools(self, event: Any) -> None:
        self.code_notes()
        try:
            items = [*event.function_calls, *event.function_call_outputs]
        except Exception as exc:
            self.error("writing tool calls", exc)
        else:
            self.catch_up(items)
            self.write_items(items, "writing tool calls")
        try:
            if signed := self.signatures(event.function_calls):
                self.write(signed)
        except Exception as exc:
            self.error("reading the model's thought signatures", exc)

    def on_tool_update(self, event: Any) -> None:
        self.catch_up()  # a tool that ended: its late result is in the history by now

    async def finish(self, ctx: Any, session: Any) -> None:
        self.code_notes()
        self.catch_up()
        if self.audio is not None:
            try:
                await self.audio.aclose()
                self.meta["audio_started_at"] = self.audio.recording_started_at
            except Exception as exc:
                self.error("closing the audio", exc)
        try:
            write_json(self.folder / "session_report.json", ctx.make_session_report(session).to_dict())
        except Exception as exc:
            self.error("writing the session report", exc)
        self.meta["finished"] = True
        try:
            self.save()
        except Exception as exc:
            self.error("finishing", exc)


async def _record_audio(recorder: _Recorder, session: Any, path: Path, recorder_io: Any) -> None:
    try:
        heard, played = session.input.audio, session.output.audio
    except Exception as exc:
        recorder.error("reading the call's audio", exc)
        return
    if heard is None or played is None:
        # as LiveKit itself does: a recorder with nothing after it never reports the end of a reply
        recorder.note("no audio recorded: the session has no audio input or no audio output")
        return
    try:
        rec = recorder_io(agent_session=session)
        session.input.audio = rec.record_input(heard)
        session.output.audio = rec.record_output(played)
        await rec.start(output_path=path)
        recorder.audio = rec
        recorder.meta["audio_started_at"] = rec.recording_started_at
        recorder.save()  # so the audio is found if the process stops mid-call
    except Exception as exc:
        recorder.error("starting the audio", exc)
        if recorder.audio is None:
            try:
                session.input.audio, session.output.audio = heard, played  # the call's audio as it was
            except Exception as restore:
                recorder.error("putting the call's audio back", restore)


async def record(
    ctx: Any,
    session: Any,
    folder: Path,
    *,
    agent_name: str,
    agent_inputs: dict[str, Any] | None = None,
    agent_version: str | None = None,
    audio: bool = True,
    _recorder_io: Any = RecorderIO,
    _warm: Any = warm_up,
) -> Path | None:
    """Starts recording this job's call into a new folder inside ``folder``; returns it, or None if it cannot."""
    try:  # before the recorder's own resampler: see warm_up
        _warm()
    except Exception as exc:
        logger.warning(f"voiceregress recorder: could not warm LiveKit's resampler: {type(exc).__name__}: {exc}")
    try:
        # rooms for inbound phone calls are named after the caller's number: new_folder keeps it out of the call id
        target = new_folder(Path(folder), str(getattr(ctx.room, "name", "") or "call"))
        recorder = _Recorder(
            target, session, agent_name=agent_name, agent_inputs=agent_inputs, agent_version=agent_version
        )
    except Exception as exc:
        logger.warning(f"voiceregress recorder: not recording: {type(exc).__name__}: {exc}")
        return None
    recorder.catch_up()  # what was said before the recorder was attached
    recorder.before_the_call()
    for name, handler in (
        ("conversation_item_added", recorder.on_item),
        ("function_tools_executed", recorder.on_tools),
        ("tool_execution_updated", recorder.on_tool_update),
    ):
        try:
            session.on(name, handler)
        except Exception as exc:
            recorder.error(f"attaching to the session ({name})", exc)
    if audio:
        await _record_audio(recorder, session, target / AUDIO, _recorder_io)

    async def finish() -> None:
        await recorder.finish(ctx, session)

    try:
        ctx.add_shutdown_callback(finish)
    except Exception as exc:
        recorder.error("registering the end of the call", exc)
    return target
