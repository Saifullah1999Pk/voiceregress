"""A recording folder (format "voiceregress 1", written by the LiveKit or the Pipecat recorder) as a call record.

Plain JSON and WAV: no framework and no agent is imported. The conversation is what the model was given, with every
tool call and result: LiveKit's session report when there is one, otherwise the items written during the call (the
Pipecat recorder writes only those). Items have LiveKit's chat-item shape. The caller's audio is ``audio.ogg`` (LiveKit:
48 kHz, the caller on channel 0) or ``caller.wav`` (mono).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import wave
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ConfigDict

from voiceregress.schema.base import Model, SchemaError, parse
from voiceregress.schema.calls import CallRecord, SafeId
from voiceregress.schema.cases import INVALID_JSON

AUDIO = "audio.ogg"
AUDIO_RATE = 48000  # LiveKit's RecorderIO: Ogg Opus, channel 0 the caller, channel 1 the agent
CALLER_WAV = "caller.wav"  # the Pipecat recorder: the caller only, 16-bit mono
RECORDER = "voiceregress 1"  # the folder's format


class Recording(Model):
    """``recording.json``: written when the call starts and again when it ends."""

    model_config = ConfigDict(extra="allow")

    recorder: str
    framework: str = "livekit"  # folders written before the field came from the LiveKit recorder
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


def _written_during(folder: Path) -> tuple[list[dict[str, Any]], int]:
    """The items, in order, and how many lines could not be read (a write that failed, or the call stopped mid-write).
    An item written twice counts once, as written last: in its place, as written first."""
    items: dict[str, dict[str, Any]] = {}
    unreadable = 0
    path = folder / "events.jsonl"
    if path.exists():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            try:
                item = json.loads(line)
            except ValueError:
                item = None
            if isinstance(item, dict):
                items[f"line {n}" if item.get("id") is None else f"id {item['id']}"] = item
            else:
                unreadable += bool(line.strip())
    return sorted(items.values(), key=_in_order(0.0)), unreadable


def _in_order(start: float) -> Any:
    """A sort key by time; an item with no time keeps its place after the one before it (sorts are stable)."""
    last = start

    def key(item: Any) -> float:
        nonlocal last
        last = _time(item, last) if isinstance(item, dict) else last
        return last

    return key


def _signed(item: Any) -> bool:
    """A model's state for one step (Gemini's thought signature), written beside the conversation."""
    return isinstance(item, dict) and item.get("type") == "thought_signature" and isinstance(item.get("signature"), str)


def _same_text(a: str, b: str) -> bool:
    """As Pipecat matches a signature to a reply: spaces aside, one text starts the other."""
    a, b = " ".join(a.split()), " ".join(b.split())
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def _bookmark(item: dict[str, Any]) -> dict[str, Any]:
    mark = item.get("bookmark")
    return mark if isinstance(mark, dict) else {}


def _attach_call_signatures(events: list[dict[str, Any]], items: list[Any]) -> None:
    """A signature for a tool call goes to the call with that id, written before or after it (LiveKit: after)."""
    for item in filter(_signed, items):
        call_id = _bookmark(item).get("function_call")
        for event in events:
            if event["type"] == "tool_call" and event["id"] == call_id and not event.get("signature"):
                event["signature"] = item["signature"]
                break


def _added(item: Any) -> bool:
    """A message the agent's own code put in the conversation (developer or system), not the caller's or the agent's."""
    return isinstance(item, dict) and item.get("type") == "message" and item.get("role") in ("developer", "system")


def _message_text(item: dict[str, Any]) -> str:
    return " ".join(part for part in item.get("content", []) if isinstance(part, str))


def _time(item: dict[str, Any], default: float) -> float:
    try:
        return float(item.get("created_at", default))
    except (TypeError, ValueError):
        return default


def _seconds(value: Any) -> float | None:
    if not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value):
        return None
    return float(value)


def _spoke(item: dict[str, Any]) -> tuple[float, float | None] | None:
    """When a caller's or agent's message was spoken (LiveKit's message metrics): its start, and its end when given
    (a realtime model gives the caller's only a start). None when not usable."""
    metrics = item.get("metrics")
    if item.get("type") != "message" or item.get("role") not in ("user", "assistant") or not isinstance(metrics, dict):
        return None
    began = _seconds(metrics.get("started_speaking_at"))
    if began is None:
        return None
    if metrics.get("stopped_speaking_at") is None:
        return began, None
    stopped = _seconds(metrics.get("stopped_speaking_at"))
    return (began, stopped) if stopped is not None and stopped >= began else None


# A speaking time this far before the call's first item, or after its last, is on another clock: left out.
BEFORE_SECS, AFTER_SECS = 600.0, 3600.0


def _seen_at(item: dict[str, Any]) -> int | None:
    """The model request at which an item was first in its context (the Pipecat recorder's), if a count."""
    value = item.get("seen_at")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


def _report(folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """LiveKit's report, or why it cannot be used."""
    path = folder / "session_report.json"
    if not path.exists():
        return None, "no session report"
    try:
        report = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None, "the session report could not be read"
    if not isinstance(report, dict) or not isinstance(report.get("chat_history", {}).get("items", []), list):
        return None, "the session report could not be read"
    return report, None


def _readable(item: Any) -> bool:
    """An item the importer can use: tool calls and results need their ids, messages a list of content."""
    if not isinstance(item, dict):
        return False
    kind = item.get("type")
    if kind == "function_call":
        return isinstance(item.get("call_id"), str) and isinstance(item.get("name"), str)
    if kind == "function_call_output":
        return isinstance(item.get("call_id"), str)
    if kind == "message":
        return isinstance(item.get("content", []), list)
    return True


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
        raw = _read_json(folder / "recording.json")
        recorder = raw.get("recorder") if isinstance(raw, dict) else None
        if recorder != RECORDER:  # before the fields: a newer format may have other ones
            raise SchemaError(f"recorder: {recorder!r} is not a format this version reads ({RECORDER!r})")
        meta = parse(Recording, raw)
        gaps = [f"recorder error: {error}" for error in meta.errors]
        if not meta.finished:
            gaps.append("the recorder did not finish: the call may go on after the last event")
        report, missing = _report(folder)
        if report is not None:
            items: list[Any] = report.get("chat_history", {}).get("items", [])
            # Messages the agent's code added are only in its own conversation, never in the session's history (the
            # report): the recorder wrote them during the call (ADR-10).
            known = {i.get("id") for i in items if isinstance(i, dict)}
            during, unreadable_lines = _written_during(folder)
            # An interrupted realtime turn puts only a tool's output in the history: its call was written as it came.
            kinds = [(i.get("type"), i.get("call_id")) for i in items if isinstance(i, dict)]
            called = {c for k, c in kinds if k == "function_call"}
            lacking = {c for k, c in kinds if k == "function_call_output"} - called
            extra = [
                i
                for i in during
                if (_added(i) or _signed(i) or (i.get("type") == "function_call" and i.get("call_id") in lacking))
                and i.get("id") not in known
            ]
            if extra:  # by time; at the same time (a coarse clock) in the order they were written during the call
                written = {i.get("id"): n for n, i in enumerate(during)}
                when_written = _in_order(meta.started_at)
                items = sorted(
                    [*items, *extra],
                    key=lambda i: (
                        when_written(i),
                        written.get(i.get("id") if isinstance(i, dict) else None, len(during)),
                    ),
                )
        else:
            items, unreadable_lines = _written_during(folder)
            if meta.framework == "livekit" or missing != "no session report":  # only LiveKit writes one
                gaps.append(f"{missing}: built from what was written during the call")
        if unreadable_lines:
            gaps.append(f"{unreadable_lines} line(s) of events.jsonl could not be read")
        if not items:
            gaps.append("no conversation was written")
        unreadable = [i for i in items if not _readable(i)]
        items = [i for i in items if _readable(i)]
        if unreadable:
            gaps.append(f"{len(unreadable)} conversation item(s) could not be read and were left out")
        # lines said before the recorder was attached come before its start time: the call starts at the first
        first = min([meta.started_at, *(_time(i, meta.started_at) for i in items)])
        last = max([meta.started_at, *(_time(i, meta.started_at) for i in items)])

        def on_the_clock(times: tuple[float, float | None]) -> bool:
            return first - BEFORE_SECS <= times[0] and (times[1] or times[0]) <= last + AFTER_SECS

        spoken = {id(i): s for i in items if (s := _spoke(i)) is not None}
        if off := [k for k, s in spoken.items() if not on_the_clock(s)]:
            gaps.append(f"{len(off)} speaking time(s) far from the call's own clock were left out")
            for key in off:
                del spoken[key]
        started = min([first, *(s[0] for s in spoken.values())])
        ended = meta.started_at
        if report is not None:
            with contextlib.suppress(TypeError, ValueError):
                ended = float(report.get("timestamp", ended))
        events: list[dict[str, Any]] = []
        code_speech: list[dict[str, Any]] = []
        answered = {i.get("call_id") for i in items if i.get("type") == "function_call_output"}

        when = _in_order(started)

        def add(kind: str, item: dict[str, Any], **fields: Any) -> None:
            offset = max(0, round((when(item) - started) * 1000))
            events.append(
                {"type": kind, "seq": len(events) + 1, "offset_ms": offset, "seen_at": _seen_at(item), **fields}
            )

        waiting_text: list[dict[str, Any]] = []  # signatures for a reply's text: Pipecat writes each before its reply
        for n, item in enumerate(items):
            kind = item.get("type")
            if _signed(item) and isinstance(_bookmark(item).get("text"), str):
                waiting_text.append(item)
                continue
            if _added(item):
                if any(e["type"] == "turn" for e in events):  # the instructions before the first line stay out
                    add("note", item, role=item["role"], text=_message_text(item))
                continue
            if kind == "message" and item.get("role") in ("user", "assistant"):
                text = " ".join(part for part in item.get("content", []) if isinstance(part, str))
                speaker = "caller" if item["role"] == "user" else "agent"
                times = spoken.get(id(item))
                add(
                    "turn",
                    item,
                    speaker=speaker,
                    text=text,
                    interrupted=bool(item.get("interrupted")) or None,
                    spoke_from_ms=None if times is None else round((times[0] - started) * 1000),
                    spoke_to_ms=None if times is None or times[1] is None else round((times[1] - started) * 1000),
                )
                signed = next(
                    (w for w in waiting_text if speaker == "agent" and _same_text(text, _bookmark(w)["text"])), None
                )
                if signed is not None:  # the first reply after it with that text, never an earlier one
                    events[-1]["signature"] = signed["signature"]
                    waiting_text.remove(signed)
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
            elif kind == "function_call_output":
                if any(e.get("id") == item["call_id"] for e in events):
                    content = str(item.get("output", ""))
                    raised = True if item.get("is_error") else None  # an error, not an answer the agent read
                    add("tool_result", item, call_id=item["call_id"], ok=_ok(item), content=content, raised=raised)
                    began, done = _seconds(item.get("ran_started_at")), _seconds(item.get("ran_finished_at"))
                    if began is not None and done is not None and began <= done:
                        if on_the_clock((began, done)):
                            call = next(e for e in reversed(events) if e.get("id") == item["call_id"])
                            call["ran_from_ms"] = max(0, round((began - started) * 1000))
                            call["ran_to_ms"] = max(0, round((done - started) * 1000))
                        else:
                            gaps.append(f"the tool run of {item['call_id']} is far from the call's own clock: left out")
                else:
                    gaps.append(f"the tool result for {item['call_id']} has no tool call: left out")
            elif kind == "code_speech" and isinstance(item.get("text"), str):
                began, stopped = _seconds(item.get("started_at")), _seconds(item.get("stopped_at"))
                if began is None or (stopped is not None and stopped < began):
                    gaps.append("the code's speech outside the model's context had no usable times: left out")
                elif not on_the_clock((began, stopped)):
                    gaps.append("the code's speech far from the call's own clock was left out")
                else:
                    code_speech.append(
                        {
                            "text": item["text"],
                            "spoke_from_ms": max(0, round((began - started) * 1000)),
                            "spoke_to_ms": None if stopped is None else max(0, round((stopped - started) * 1000)),
                            "interrupted": True if item.get("interrupted") is True else None,
                        }
                    )
            elif (
                kind == "agent_config_update"
                and any(e["type"] == "turn" for e in events)
                and not (n and items[n - 1].get("type") == "agent_handoff")  # a new agent's own instructions
            ):
                at = max(0.0, when(item) - started)
                gaps.append(f"the agent's instructions or tools changed during the call, at {at:.1f} s: not recorded")
            ended = max(ended, _time(item, ended), *[t for t in spoken.get(id(item), ()) if t is not None])
        _attach_call_signatures(events, items)
        audio = []
        if meta.audio_started_at is not None and (folder / AUDIO).exists() and (folder / AUDIO).stat().st_size:
            digest = hashlib.sha256((folder / AUDIO).read_bytes()).hexdigest()
            start = max(0, round((meta.audio_started_at - started) * 1000))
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
        elif meta.audio_started_at is not None and (folder / CALLER_WAV).exists():
            path = folder / CALLER_WAV
            try:
                with wave.open(str(path), "rb") as file:
                    rate = file.getframerate()
            except (OSError, EOFError, wave.Error) as exc:
                gaps.append(f"the caller's audio could not be read: {exc}")
            else:
                audio.append(
                    {
                        "channel": "caller",
                        "file": path.resolve().as_posix(),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "sample_rate": rate,
                        "start_offset_ms": max(0, round((meta.audio_started_at - started) * 1000)),
                    }
                )
        elif meta.audio_started_at is not None:  # the audio was started, so a file was expected
            gaps.append(f"the call's audio is {'empty' if (folder / AUDIO).exists() else 'missing'}")
        return parse(
            CallRecord,
            {
                "schema_version": 1,
                "call_id": meta.call_id,
                "source": {
                    "framework": meta.framework,
                    "agent_name": meta.agent_name,
                    "agent_version": meta.agent_version,
                    "importer": "voiceregress.adapters.folder",
                },
                "started_at": _at(started),
                "ended_at": _at(ended),
                "events": events,
                "audio": audio,
                "agent_inputs": meta.agent_inputs,
                "gaps": gaps,
                "code_speech": code_speech,
                # Pipecat keeps each of a reply's parallel calls as its own message, and the reply's words after them.
                "steps_in_order": False if meta.framework == "pipecat" else None,
            },
        )
