# Research: Every tool call of an Anthropic reply

Measured 2026-12-29 with Pipecat 1.19.0 and the Anthropic SDK 1.17.0, offline.

## The limit

`services/anthropic/llm.py` keeps one `tool_use_block`. Each `content_block_start` of type `tool_use` replaces it,
and at the `tool_use` stop only that block becomes a tool call. A real `AnthropicLLMService` whose stream holds a
`book_appointment` block and then a `check_availability` block gave one call, `check_availability`. A
`tool_not_called` test on `book_appointment` passed. Claude models often ask for several tools in one reply, so this
is common, not an edge case.

## Design

As Milestone 15: the replay wraps the method that gives the service its stream, here `_create_message_stream`, on the
agent's own service. An Anthropic noter notes each `tool_use` block by its index (id, name) and its `partial_json`.
After the reply, a noted call Pipecat did not hand on is added by its name. The OpenAI noter and the Anthropic noter
share one stream wrapper.

Pipecat retries a timed-out request by calling `_create_message_stream` again from inside it. That second call goes
through the wrapper too, so each call of the method notes into its own reply: one shared reply number read a dropped
call's arguments twice, and the test for it failed.

## Tests

3 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `AnthropicLLMService` fed a stream of SDK events:
- two blocks, both seen, and `tool_not_called` on the first fails (it failed against `main`: only the second was seen);
- one block, seen once;
- Pipecat's retry inside the stream, the dropped call's arguments read once.

Mutations caught: the Anthropic stream not wrapped, its `partial_json` ignored, one reply number for every stream.

The Anthropic SDK was added to the development dependencies (through Pipecat's `anthropic` extra) so that the tests
run Pipecat's real service; users' installs do not change. Left as the README's limit: AWS Bedrock.
