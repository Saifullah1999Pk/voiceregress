# Implementation Plan: An Anthropic call with invalid arguments is judged, not retried

**Architecture:** in `adapters/pipecat/transcript.py`. `_Errors` keeps each error frame's exception with its text.
When a replay's errors are all `json.JSONDecodeError`, and a reply that stopped for its tools streamed a call whose
arguments do not parse, the observation is built from the streamed calls and the words, as when no error came.
**Spec:** `specs/017-anthropic-invalid-call/spec.md`. **Constitution check:** passes. Adapter only (II); the model's
answer is judged, a real outage stays an error (V); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_Errors.exceptions`; in `_replay`, the parse failures of an asked call are not an error |
| `tests/test_pipecat_driver.py` | an invalid last Anthropic call judged; a model error still an error; a parse failure with no such call still an error |
| `README.md` | the limit removed |

## Review focus

1. A JSONDecodeError that is not about a streamed call (the agent's own code, another processor).
2. The words and calls of a reply cut short by the raise.
