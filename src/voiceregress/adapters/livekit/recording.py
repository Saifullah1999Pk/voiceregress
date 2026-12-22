"""A recording folder (written by ``record``) as a call record. Plain JSON: neither LiveKit nor the agent is imported.

The conversation is LiveKit's own: the session report's chat history, which is what the model was given, with every
tool call and result, also those the caller cut off. When the report is missing, the items written during the call
are used instead, and the record says so.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ConfigDict

from voiceregress.schema.base import Model, SchemaError, parse
from voiceregress.schema.calls import CallRecord, SafeId
from voiceregress.schema.cases import INVALID_JSON

AUDIO = "audio.ogg"
AUDIO_RATE = 48000  # LiveKit's RecorderIO: Ogg Opus, channel 0 the caller, channel 1 the agent
RECORDER = "voiceregress 1"  # the folder's format


class Recording(Model):
    """``recording.json``: written when the call starts and again when it ends."""

    model_config = ConfigDict(extra="allow")

    recorder: str
    call_id: SafeId
    agent_name: str
    agent_version: str | None = None
    agent_inputs: dict[str, Any] = {}
    started_at: float
    audio_started_at: float | None = None
    finished: bool = False
    errors: list[str] = []


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise SchemaError(f"{path.parent.name} is not a recording: it has no {path.name}") from None
    except (ValueError, UnicodeDecodeError) as exc:
        raise SchemaError(f"{path.name} is not a JSON file: {exc}") from exc


def _written_during(folder: Path) -> list[dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {}
    path = folder / "events.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue  # the last line of a call that stopped mid-write
            if isinstance(item, dict):
                items.setdefault(str(item.get("id", len(items))), item)
    return sorted(items.values(), key=lambda i: float(i.get("created_at", 0)))


def _ok(output: dict[str, Any]) -> bool:
    """A tool that raised failed; so did one that answered ``{"ok": false}`` or ``{"success": false}``."""
    if output.get("is_error"):
        return False
    try:
        content = json.loads(str(output.get("output", "")))
    except ValueError:
        return True
    return not (isinstance(content, dict) and (content.get("ok") is False or content.get("success") is False))


def _arguments(text: Any) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except (TypeError, ValueError):
        value = None
    return value if isinstance(value, dict) else {INVALID_JSON: text}


def _at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class RecordingSource:
    """Reads a recording folder. Refuses one it cannot read; lists what is missing in ``gaps``."""

    def load(self, folder: Path) -> CallRecord:
        meta = parse(Recording, _read_json(folder / "recording.json"))
        if meta.recorder != RECORDER:
            raise SchemaError(f"recorder: {meta.recorder!r} is not a format this version reads ({RECORDER!r})")
        gaps = [f"recorder error: {error}" for error in meta.errors]
        if not meta.finished:
            gaps.append("the recorder did not finish: the call may go on after the last event")
        ended = meta.started_at
        report_path = folder / "session_report.json"
        if report_path.exists():
            report = _read_json(report_path)
            items = report.get("chat_history", {}).get("items", [])
            ended = float(report.get("timestamp", ended))
        else:
            items = _written_during(folder)
            gaps.append("no session report: built from what was written during the call")
        events: list[dict[str, Any]] = []
        answered = {i.get("call_id") for i in items if i.get("type") == "function_call_output"}

        def add(kind: str, item: dict[str, Any], **fields: Any) -> None:
            offset = max(0, round((float(item.get("created_at", meta.started_at)) - meta.started_at) * 1000))
            events.append({"type": kind, "seq": len(events) + 1, "offset_ms": offset, **fields})

        for item in items:
            kind = item.get("type")
            if kind == "message" and item.get("role") in ("user", "assistant"):
                text = " ".join(part for part in item.get("content", []) if isinstance(part, str))
                speaker = "caller" if item["role"] == "user" else "agent"
                add("turn", item, speaker=speaker, text=text, interrupted=bool(item.get("interrupted")) or None)
            elif kind == "function_call":
                add(
                    "tool_call",
                    item,
                    id=item["call_id"],
                    name=item["name"],
                    arguments=_arguments(item.get("arguments")),
                )
                if item["call_id"] not in answered:
                    gaps.append(f"the tool call {item['name']} ({item['call_id']}) has no result")
            elif kind == "function_call_output" and any(e.get("id") == item.get("call_id") for e in events):
                add("tool_result", item, call_id=item["call_id"], ok=_ok(item), content=str(item.get("output", "")))
            ended = max(ended, float(item.get("created_at", ended)))
        audio = []
        if meta.audio_started_at is not None and (folder / AUDIO).exists():
            digest = hashlib.sha256((folder / AUDIO).read_bytes()).hexdigest()
            start = max(0, round((meta.audio_started_at - meta.started_at) * 1000))
            for track, channel in enumerate(("caller", "agent")):
                audio.append(
                    {
                        "channel": channel,
                        "file": (folder / AUDIO).resolve().as_posix(),
                        "sha256": digest,
                        "sample_rate": AUDIO_RATE,
                        "start_offset_ms": start,
                        "track": track,
                    }
                )
        return parse(
            CallRecord,
            {
                "schema_version": 1,
                "call_id": meta.call_id,
                "source": {
                    "framework": "livekit",
                    "agent_name": meta.agent_name,
                    "agent_version": meta.agent_version,
                    "importer": "voiceregress.adapters.livekit.recording",
                },
                "started_at": _at(meta.started_at),
                "ended_at": _at(ended),
                "events": events,
                "audio": audio,
                "agent_inputs": meta.agent_inputs,
                "gaps": gaps,
            },
        )
