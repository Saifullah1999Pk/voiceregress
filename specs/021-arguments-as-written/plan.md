# Implementation Plan: A tool call's invalid arguments kept as written

**Architecture:** in `adapters/pipecat/transcript.py`, `_replay`. When the agent's service has
`_process_function_calls(context, function_calls)` (OpenAI Responses), it is wrapped: each returned call whose raw
arguments in `function_calls` do not parse gets `{NOT_AN_OBJECT: raw}`. When it has `_function_call(context, call)`
(Google interactions), the same for `call["arguments"]`. **Spec:** `specs/021-arguments-as-written/spec.md`.
**Constitution check:** passes. Adapter only (II); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_raw_arguments(raw) -> dict | None`; the two wraps in `_replay` |
| `tests/test_pipecat_driver.py` | the real Responses HTTP service with invalid and valid arguments; the real Google interactions service's conversion |
| `README.md` | the limit removed |

## Review focus

1. Calls dropped by Responses after a stream error (it filters calls with no arguments).
2. Pairing returned calls with their raw arguments.
