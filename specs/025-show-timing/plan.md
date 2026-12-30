# Implementation Plan: Show interruptions and timing

**Architecture:** two optional fields on `TurnEvent`; `adapters/folder.py` reads them from each message's LiveKit
metrics; a framework-free `evaluation/timing.py` works out replies and cut-offs from a `CallRecord`; the CLI's new
`show` command and `check` print them. `adapters/livekit/recorder.py` gains `warm_up()`. **Spec:**
`specs/025-show-timing/spec.md`. **Constitution check:** passes. The core imports no framework (II): timing is plain
code over the record. Privacy (VII): no new data leaves the machine; the times are numbers. A recorder that never
breaks a call (Milestone 3): `warm_up` failures are logged. Test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/calls.py`, `schemas/call-record-v1.json` | `TurnEvent.spoke_from_ms`, `spoke_to_ms` |
| `adapters/folder.py` | `_spoke(item, started)`; the call's start includes speaking times |
| `evaluation/timing.py` | `Reply(event_seq, after_ms)`, `CutOff(event_seq, into_ms)`, `replies(call)`, `cut_offs(call)` |
| `cli/main.py` | `show` command; timing line in `check` |
| `adapters/livekit/recorder.py` | `warm_up()`; `record()` calls it |
| `README.md`, `docs/new-agent.md` | `show`; the warm-up; the limit narrowed |
| tests | `test_recording.py`, `test_timing.py`, `test_cli.py`, `test_recorder.py`, `test_schema.py` |

## Review focus

1. Offsets: speaking times before the first item, and the start of the call moving for records that had none.
2. A reply measured across another caller turn, or across a note, or from a caller turn with no end time.
3. A cut-off with no caller turn inside it, or a caller turn that began before the agent's.
4. `warm_up` raising, or blocking the call's event loop for long.
5. Any change to existing records' offsets or started_at when they hold no speaking times.
