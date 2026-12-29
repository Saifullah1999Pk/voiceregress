# Implementation Plan: A tool call AWS Bedrock dropped is not a pass

**Architecture:** as Milestones 15-16, in `adapters/pipecat/transcript.py`. Pipecat's Bedrock service gets its
response from `_create_converse_stream(client, request_params)`, whose `stream` holds event dicts. The replay wraps
that method on the agent's own service and passes `stream` through `_Streamed` with a Bedrock noter
(`contentBlockStart` with `toolUse`; `contentBlockDelta` with `toolUse.input`). A reply whose request offers only
Pipecat's `no_operation` tool is marked ignored, and its calls are not added. Bedrock's calls do not wait for a stop.
**Spec:** `specs/018-bedrock-dropped-call/spec.md`. **Constitution check:** passes. Adapter only (II); the model's
answer judged (V); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_note_bedrock`; `_create_converse_stream` wrapped in `_replay`; ignored replies |
| `tests/test_pipecat_driver.py` | a real `AWSBedrockLLMService`: an invalid and a valid call; one call once; the placeholder tool's reply |
| `pyproject.toml`, `uv.lock` | `pipecat-ai[anthropic,aws]` in the dev group |
| `README.md` | the Bedrock limit removed |

## Review focus

1. The response dict: everything Pipecat reads from it besides `stream`.
2. The placeholder tool's detection.
