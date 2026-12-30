# Implementation Plan: Speaking times on Pipecat

**Architecture:** the Pipecat recorder (an observer) keeps spans of the caller's and the agent's speech and the times
the caller cut in; when it writes a batch of messages it gives the one caller message and the one agent message the
spans that began before, as `metrics`, the format the LiveKit recordings' importer reads. **Spec:**
`specs/027-pipecat-timing/spec.md`. **Constitution check:** passes. Adapter only (II); the recorder never raises into
a call (errors are written down); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/recorder.py` | speaking frames observed; `_speaking_times(items)`; `_clock` (tests) |
| `tests/test_pipecat_recorder.py` | fake-clock cases; a real pipeline both ways |
| `README.md` | Pipecat records have times |

## Review focus

1. Speech given to the wrong message: tool steps between, a reply still speaking, a caller turn before its message.
2. Interruption frames at other times (the agent silent; several per cut).
3. The default clock still the module's `time` (earlier tests patch it).
