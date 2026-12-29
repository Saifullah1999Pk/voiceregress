# Implementation Plan: Every tool call of an Anthropic reply

**Architecture:** as Milestone 15, in `adapters/pipecat/transcript.py`. Pipecat's Anthropic service gets its stream
from `_create_message_stream`. The replay wraps that method on the agent's own service, and passes the stream through
`_Streamed` with an Anthropic noter. It notes each `content_block_start` of type `tool_use` (by block index: id,
name) and each `content_block_delta` with `partial_json` for that index. After the reply, a noted call Pipecat did not
hand on is added, as in Milestone 15. The OpenAI noter becomes one of two functions `_Streamed` takes.
**Spec:** `specs/016-parallel-calls/spec.md`. **Constitution check:** passes. Adapter only (II); test-first (VI);
the model's answer is judged, not turned into an error (V).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_note_openai(chunk, note)`, `_note_anthropic(event, note)`; `_Streamed(stream, noter, note)`; `_create_message_stream` wrapped in `_replay` |
| `tests/test_pipecat_driver.py` | a real `AnthropicLLMService` fed two `tool_use` blocks, and one |
| `pyproject.toml`, `uv.lock` | `pipecat-ai[anthropic]` in the dev group |
| `README.md` | the limit: only AWS Bedrock left |

## Review focus

1. Block indexes across replies; a block with no `partial_json`.
2. Pipecat's own use of the events (text, thinking, usage) unchanged through the wrapper.
