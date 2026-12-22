"""Recording a live Pipecat call into a folder that ``voiceregress import`` reads.

    recorder = CallRecorder(Path("recordings"), agent_name="my-agent", agent_inputs={...})
    task = PipelineTask(pipeline, observers=[recorder])

An observer sees every frame without being in the pipeline, so the recorder cannot hold a frame up. Each time the
model's context passes, the messages not yet written go to ``events.jsonl`` (as the LiveKit recorder writes them);
the caller's audio goes to ``caller.wav``; the call ends with an ``EndFrame`` or ``CancelFrame`` (or ``finish()``).
Nothing is uploaded. Any error is logged and written down, never raised into the pipeline.
"""

from __future__ import annotations

import json
import logging
import time
import wave
from collections import Counter
from pathlib import Path
from typing import Any

from pipecat.frames.frames import CancelFrame, EndFrame, InputAudioRawFrame, LLMContextFrame
from pipecat.observers.base_observer import BaseObserver, FramePushed

from voiceregress.adapters.folder import CALLER_WAV
from voiceregress.adapters.folder_writer import FolderWriter, new_folder

logger = logging.getLogger("voiceregress.recorder")


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # OpenAI content parts
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _fingerprint(message: Any) -> str:
    return json.dumps(message, sort_keys=True, default=str)


class CallRecorder(BaseObserver):
    def __init__(
        self,
        folder: Path,
        *,
        agent_name: str,
        agent_inputs: dict[str, Any] | None = None,
        agent_version: str | None = None,
        name: str = "call",
    ) -> None:
        super().__init__(observe_every_push=False)  # each frame once, however many processors it passes
        self.folder: Path | None = None
        self._writer: FolderWriter | None = None
        self._written: Counter[str] = Counter()
        self._last: list[str] = []
        self._items = 0
        self._wav: wave.Wave_write | None = None
        self._format: tuple[int, int] | None = None
        self._said: set[str] = set()
        self._finished = False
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
        try:
            if isinstance(frame, LLMContextFrame):
                self._context(frame.context)
            elif isinstance(frame, InputAudioRawFrame):
                self._audio(frame)
            elif isinstance(frame, EndFrame | CancelFrame):
                await self.finish()
        except Exception as exc:
            self._error(f"recording a {type(frame).__name__}", exc)

    def _item(self, kind: str, **fields: Any) -> dict[str, Any]:
        self._items += 1
        return {"id": f"item_{self._items}", "type": kind, "created_at": time.time(), **fields}

    def _items_of(self, message: Any) -> list[dict[str, Any]]:
        if not isinstance(message, dict):
            self._once("a message in a model-specific format was left out")
            return []
        role = message.get("role")
        if role == "tool":
            output = message.get("content")
            return [
                self._item(
                    "function_call_output",
                    call_id=str(message.get("tool_call_id")),
                    output=output if isinstance(output, str) else json.dumps(output, default=str),
                    is_error=False,
                )
            ]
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

    def _context(self, context: Any) -> None:
        """Writes the messages not written yet: a message seen twice in the context is written twice, once each."""
        assert self._writer is not None
        messages = list(context.get_messages())
        prints = [_fingerprint(m) for m in messages]
        if prints[: len(self._last)] != self._last:
            self._once("the model's context was changed during the call: messages it dropped are kept as written")
        self._last = prints
        seen: Counter[str] = Counter()
        new = []
        for message, print_ in zip(messages, prints, strict=True):
            seen[print_] += 1
            if seen[print_] > self._written[print_]:
                self._written[print_] += 1
                new.append(message)
        items = [item for message in new for item in self._items_of(message)]
        if items:
            self._writer.write(items)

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

    async def finish(self) -> None:
        """The end of the call: closes the audio and marks the folder finished. Called once; later calls do nothing."""
        if self._writer is None or self._finished:
            return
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
