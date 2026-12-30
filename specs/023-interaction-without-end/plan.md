# Implementation Plan: An interaction whose stream never says it ended could not run

**Architecture:** in `adapters/pipecat/transcript.py`, the `_handle_event` wrap of Milestone 22 also counts the
interaction's events and notes its end. `_noting_unfinished` returns a check run after the reply: events but no end
adds "the interaction's stream ended without saying how it ended". **Spec:**
`specs/023-interaction-without-end/spec.md`. **Constitution check:** passes. Adapter only (II); a reply that cannot
be judged is an error (V); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_noting_unfinished(llm, unfinished) -> Callable[[], None]` |
| `tests/test_pipecat_driver.py` | an open call and a stream that stops; words and a stream that stops; a completed interaction |
| `README.md` | the limit removed |

## Review focus

1. A normal interaction wrongly made an error.
2. A replay with an error from Pipecat and no end: the error, not this.
