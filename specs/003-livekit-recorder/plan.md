# Implementation Plan: Recording from LiveKit

**Architecture:** the recorder is part of the LiveKit adapter. It writes a folder per call; the importer turns a folder
into a call record. The core gains two optional fields and a function that lists replay modes; it still imports no
framework.
**Spec:** `specs/003-livekit-recorder/spec.md`. **Constitution check:** passes. Principle VII (audio never in the
repository) is met by writing recordings only where the user says.

## A recording folder

| File | Written | Holds |
| --- | --- | --- |
| `recording.json` | at the start, again at the end | recorder version, agent name and version, agent inputs, start time, `finished`, `errors` |
| `events.jsonl` | as the call goes | each conversation item and tool batch, one JSON line each, flushed |
| `session_report.json` | at the end | LiveKit's `SessionReport.to_dict()` |
| `audio.ogg` | during the call | Ogg Opus, 48 kHz, channel 0 the caller, channel 1 the agent (LiveKit's `RecorderIO`) |

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/calls.py` | `TurnEvent.interrupted: bool \| None`, `AudioRef.track: int \| None` |
| `regression/modes.py` | `replay_modes(call) -> dict[mode, str \| None]` (None: possible; text: why not) |
| `adapters/livekit/recording.py` | `RecordingSource.load(folder) -> CallRecord` (no LiveKit import) |
| `adapters/livekit/recorder.py` | `record(ctx, session, folder, *, agent_name, agent_inputs, agent_version, audio=True)` |
| `cli/main.py` | `import` takes a recording folder; `import` and `check` print replay modes |

## Review focus

1. A recorder error inside a LiveKit event handler must not reach the session.
2. Times: LiveKit's `created_at` are Unix seconds; offsets are from the session's start, never negative.
3. `function_call_output` with `is_error`, and calls with no output, map to results honestly.
4. A crash after some lines: `events.jsonl` alone gives a record whose gaps say the report is missing.
