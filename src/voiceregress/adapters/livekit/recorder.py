"""Recording a live LiveKit call into a folder that ``voiceregress import`` reads.

    folder = await record(ctx, session, Path("recordings"), agent_name="my-agent", agent_inputs={...})

Call it after ``session.start(...)``. It writes ``recording.json`` at once, each conversation item and tool batch to
``events.jsonl`` as it happens, the caller's and the agent's audio to ``audio.ogg`` during the call (LiveKit's
RecorderIO), and LiveKit's session report when the job shuts down. Nothing is uploaded: LiveKit's own recording
option would also send the audio to LiveKit Cloud. Any error is logged and written down, never raised into the call.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from livekit.agents import llm
from livekit.agents.voice.recorder_io import RecorderIO

from voiceregress.adapters.livekit.recording import AUDIO, RECORDER

logger = logging.getLogger("voiceregress.recorder")


def _item(item: Any) -> dict[str, Any]:
    """An item as LiveKit's session report writes it, so both files have one shape."""
    items: list[dict[str, Any]] = llm.ChatContext(items=[item]).to_dict(exclude_timestamp=False)["items"]
    return items[0]


def _folder_for(root: Path, room: str) -> Path:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", room).strip("-._") or "call"
    stem = f"{name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    for n in range(1, 1000):
        folder = root / (stem if n == 1 else f"{stem}-{n}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue
    raise FileExistsError(f"no free folder name for {stem} in {root}")


class _Recorder:
    def __init__(self, folder: Path, meta: dict[str, Any]) -> None:
        self.folder = folder
        self.meta = meta
        self.audio: Any = None
        self._write_meta()

    def _write_meta(self) -> None:
        (self.folder / "recording.json").write_text(json.dumps(self.meta, indent=2), encoding="utf-8")

    def error(self, where: str, exc: BaseException) -> None:
        logger.warning(f"voiceregress recorder: {where}: {type(exc).__name__}: {exc}")
        self.meta["errors"].append(f"{where}: {type(exc).__name__}: {exc}"[:300])
        with contextlib.suppress(Exception):
            self._write_meta()

    def write(self, items: Iterable[Any]) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as file:
            for item in items:
                file.write(json.dumps(_item(item)) + "\n")
            file.flush()

    def on_item(self, event: Any) -> None:
        try:
            self.write([event.item])
        except Exception as exc:
            self.error("writing a conversation item", exc)

    def on_tools(self, event: Any) -> None:
        try:
            self.write([*event.function_calls, *event.function_call_outputs])
        except Exception as exc:
            self.error("writing tool calls", exc)

    async def finish(self, ctx: Any, session: Any) -> None:
        if self.audio is not None:
            try:
                await self.audio.aclose()
                self.meta["audio_started_at"] = self.audio.recording_started_at
            except Exception as exc:
                self.error("closing the audio", exc)
        try:
            report = ctx.make_session_report(session).to_dict()
            (self.folder / "session_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        except Exception as exc:
            self.error("writing the session report", exc)
        self.meta["finished"] = True
        try:
            self._write_meta()
        except Exception as exc:
            self.error("finishing", exc)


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
        recorder = _Recorder(target, meta)
    except Exception as exc:
        logger.warning(f"voiceregress recorder: not recording: {type(exc).__name__}: {exc}")
        return None
    try:
        recorder.write(session.history.items)  # what was said before the recorder was attached
        session.on("conversation_item_added", recorder.on_item)
        session.on("function_tools_executed", recorder.on_tools)
    except Exception as exc:
        recorder.error("attaching to the session", exc)
    if audio:
        heard, played = session.input.audio, session.output.audio
        try:
            rec = _recorder_io(agent_session=session)
            session.input.audio = rec.record_input(heard)
            session.output.audio = rec.record_output(played)
            await rec.start(output_path=target / AUDIO)
            recorder.audio = rec
        except Exception as exc:
            session.input.audio, session.output.audio = heard, played  # the call's audio as it was
            recorder.error("starting the audio", exc)

    async def finish() -> None:
        await recorder.finish(ctx, session)

    try:
        ctx.add_shutdown_callback(finish)
    except Exception as exc:
        recorder.error("registering the end of the call", exc)
    return target
