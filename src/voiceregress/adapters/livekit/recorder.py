"""Recording a live LiveKit call into a folder that ``voiceregress import`` reads.

    folder = await record(ctx, session, Path("recordings"), agent_name="my-agent", agent_inputs={...})

Call it after ``session.start(...)``. It writes ``recording.json`` at once, each conversation item and tool batch to
``events.jsonl`` as it happens, the caller's and the agent's audio to ``audio.ogg`` during the call (LiveKit's
RecorderIO), and LiveKit's session report when the job shuts down. Nothing is uploaded: LiveKit's own recording
option would also send the audio to LiveKit Cloud. Any error is logged and written down, never raised into the call.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from livekit.agents import llm
from livekit.agents.voice.recorder_io import RecorderIO

from voiceregress.adapters.folder import AUDIO, RECORDER
from voiceregress.store.redact import has_phone

logger = logging.getLogger("voiceregress.recorder")
MAX_ERRORS = 20


def _write_json(path: Path, value: Any) -> None:
    """Whole or not at all: a crash while writing leaves the previous file."""
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(value, indent=2), encoding="utf-8")
    os.replace(part, path)


def _item(item: Any) -> dict[str, Any]:
    """An item as LiveKit's session report writes it, so both files have one shape."""
    items: list[dict[str, Any]] = llm.ChatContext(items=[item]).to_dict(exclude_timestamp=False)["items"]
    return items[0]


def _folder_for(root: Path, room: str) -> Path:
    # rooms for inbound phone calls are named after the caller's number: it must not become the call id
    name = "call" if has_phone(room) else re.sub(r"[^A-Za-z0-9._-]+", "-", room).strip("-._") or "call"
    stem = f"{name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    for n in range(1, 1000):
        folder = root / (stem if n == 1 else f"{stem}-{n}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue
    raise FileExistsError(f"no free folder name for {stem} in {root}")


def _current_agent(session: Any) -> Any:
    """The session's agent, or None: LiveKit raises while no agent is running (before start, after a failed start)."""
    try:
        return getattr(session, "current_agent", None)
    except Exception:
        return None


class _Recorder:
    def __init__(self, folder: Path, meta: dict[str, Any], session: Any = None) -> None:
        self.folder = folder
        self.meta = meta
        self.audio: Any = None
        self._session = session
        self._noted: set[str] = set()  # ids of the agent's code's messages already written
        self._write_meta()

    def _write_meta(self) -> None:
        _write_json(self.folder / "recording.json", self.meta)

    def note(self, text: str) -> None:
        """Written down once per kind of error at most, and no more than ``MAX_ERRORS`` in all."""
        errors: list[str] = self.meta["errors"]
        if len(errors) < MAX_ERRORS:
            errors.append(text[:300])
        elif len(errors) == MAX_ERRORS:
            errors.append("and more errors after these: see the agent's log")
        else:
            return
        with contextlib.suppress(Exception):
            self._write_meta()

    def error(self, where: str, exc: BaseException) -> None:
        logger.warning(f"voiceregress recorder: {where}: {type(exc).__name__}: {exc}")
        self.note(f"{where}: {type(exc).__name__}: {exc}")

    def write(self, items: Iterable[Any]) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as file:
            for item in items:
                file.write(json.dumps(_item(item)) + "\n")
            file.flush()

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
                self.write(new)
                self._noted.update(item.id for item in new)
        except Exception as exc:
            self.error("reading the agent's own conversation", exc)

    def write_raw(self, items: Iterable[dict[str, Any]]) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as file:
            for item in items:
                file.write(json.dumps(item) + "\n")
            file.flush()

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
            self.write([event.item])
        except Exception as exc:
            self.error("writing a conversation item", exc)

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
            self.write([*event.function_calls, *event.function_call_outputs])
        except Exception as exc:
            self.error("writing tool calls", exc)
        try:
            if signed := self.signatures(event.function_calls):
                self.write_raw(signed)
        except Exception as exc:
            self.error("reading the model's thought signatures", exc)

    async def finish(self, ctx: Any, session: Any) -> None:
        self.code_notes()
        if self.audio is not None:
            try:
                await self.audio.aclose()
                self.meta["audio_started_at"] = self.audio.recording_started_at
            except Exception as exc:
                self.error("closing the audio", exc)
        try:
            _write_json(self.folder / "session_report.json", ctx.make_session_report(session).to_dict())
        except Exception as exc:
            self.error("writing the session report", exc)
        self.meta["finished"] = True
        try:
            self._write_meta()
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
        recorder._write_meta()  # so the audio is found if the process stops mid-call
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
) -> Path | None:
    """Starts recording this job's call into a new folder inside ``folder``; returns it, or None if it cannot."""
    try:
        target = _folder_for(Path(folder), str(getattr(ctx.room, "name", "") or "call"))
        meta: dict[str, Any] = {
            "recorder": RECORDER,
            "call_id": target.name,
            "agent_name": agent_name,
            "agent_version": agent_version,
            "agent_inputs": agent_inputs or {},
            "started_at": time.time(),
            "audio_started_at": None,
            "finished": False,
            "errors": [],
        }
        recorder = _Recorder(target, meta, session)
    except Exception as exc:
        logger.warning(f"voiceregress recorder: not recording: {type(exc).__name__}: {exc}")
        return None
    try:
        recorder.write(session.history.items)  # what was said before the recorder was attached
        recorder.before_the_call()
        session.on("conversation_item_added", recorder.on_item)
        session.on("function_tools_executed", recorder.on_tools)
    except Exception as exc:
        recorder.error("attaching to the session", exc)
    if audio:
        await _record_audio(recorder, session, target / AUDIO, _recorder_io)

    async def finish() -> None:
        await recorder.finish(ctx, session)

    try:
        ctx.add_shutdown_callback(finish)
    except Exception as exc:
        recorder.error("registering the end of the call", exc)
    return target
