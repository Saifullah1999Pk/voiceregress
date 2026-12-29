# Implementation Plan: A tool call Pipecat dropped is not a pass

**Architecture:** all in `adapters/pipecat/transcript.py`. Pipecat's OpenAI-style services (its OpenAI base and
everything built on it, SambaNova included) get the model's stream from `get_chat_completions`. The replay wraps that
method on the agent's own service: the stream it returns is passed through `_Streamed`, which notes every tool call in
every chunk (by index: id, name, arguments) and forwards the rest (`async with`, `close`) to the real stream. After the
reply, a noted call Pipecat did not hand on is added to the observation by its name, its arguments parsed or kept as
written under `NOT_AN_OBJECT`. Arguments Pipecat did hand on that are not an object are kept the same way.
**Spec:** `specs/015-dropped-tool-calls/spec.md`. **Constitution check:** passes. Adapter only (II); failure is not
error (V): the model asking for a tool is what it did, so a test judges it, and nothing is retried; test-first (VI);
no data leaves (VII).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `NOT_AN_OBJECT`, `_arguments`, `_parsed`, `_Streamed`; `get_chat_completions` wrapped in `_replay` |
| `tests/test_pipecat_driver.py` | a real `OpenAILLMService` whose stream asks with invalid, valid and non-object arguments; two calls in one chunk; SambaNova's empty arguments; the stream still opened and closed; two replays at once |
| `README.md` | the limit replaced by what happens |
| `specs/015-dropped-tool-calls/research.md` | the measurement, the review |

## Review focus

1. A call counted twice (handed on and noted), or a call of one reply attributed to another.
2. The stream: everything Pipecat's services do with it still works through the wrapper.
3. Services that do not use `get_chat_completions`: unchanged, and listed as limits.
