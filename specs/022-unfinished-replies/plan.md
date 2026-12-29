# Implementation Plan: A reply the model never finished could not run

**Architecture:** in `adapters/pipecat/transcript.py`, `_replay`: on the agent's own service, `_handle_finish_reason`
(Gemini) and `_handle_event` (Google interactions) are wrapped to note an unfinished reply. After the reply, a noted
one makes the observation an error naming it. **Spec:** `specs/022-unfinished-replies/spec.md`. **Constitution
check:** passes. Adapter only (II); a reply that cannot be judged is an error, not a failure (V); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_UNFINISHED` (Gemini reasons); `_noting_unfinished(llm, notes)` |
| `tests/test_pipecat_driver.py` | real Gemini chunks (malformed, token limit, stop, safety); real interactions events (incomplete, failed, completed) |
| `README.md` | the limit replaced |

## Review focus

1. A normal reply wrongly made an error (reasons, statuses).
2. The notes kept per replay.
