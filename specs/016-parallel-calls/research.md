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

Pipecat runs an Anthropic reply's calls only when the reply stops for them (`stop_reason` `tool_use`). The noter keeps
each reply's stop, and its calls count only after that stop; an OpenAI-style reply's calls count whatever it stopped
for, as Pipecat runs them so.

## Review

The independent review found:
- **Important**: calls of a reply that stopped for `max_tokens` or `refusal`, or with no stop, were reported, though
  Pipecat runs none of them. Now they count only after a `tool_use` stop; a test for four other stops.
- **Minor**: the first build said Pipecat's retry calls `_create_message_stream` again from inside it. It does not:
  it calls the API again inside the same call, before any stream exists. The test that re-entered the method was
  replaced by one that drives Pipecat's own retry through its client (two requests, the reply read once).
- **Minor**: the fake streams had one argument piece per call and no other blocks. They now send arguments in pieces
  after an empty one, as the API does, with thinking, a server tool and words around the calls.
- **Minor**: the README did not say that invalid arguments in Anthropic's last call make the test "could not run",
  or that three services replace invalid arguments with `{}`. It does now.

## Tests

9 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `AnthropicLLMService`; its client is faked to
stream the SDK's own event models:
- two calls (arguments in pieces) both seen, and `tool_not_called` on the first fails (against `main` only the second
  was seen);
- one call seen once;
- no call seen after `max_tokens`, `refusal`, `end_turn` or no stop;
- thinking, a server tool and words around the calls change nothing;
- Pipecat's retry after a timeout reads the reply once;
- a stream cut off by the time limit is closed.

Mutations caught: the Anthropic stream not wrapped, its argument pieces replaced instead of joined, the `tool_use`
type check gone, no stop gate, OpenAI-style replies made to wait for a stop. Close to equivalent, and left: closing
the inner stream after the outer one (cancellation closes it anyway), and one reply number for every stream
(Pipecat reads one stream per reply).

The Anthropic SDK was added to the development dependencies (through Pipecat's `anthropic` extra) so that the tests
run Pipecat's real service; users' installs do not change. Left as the README's limits: AWS Bedrock; Anthropic's
invalid last call ("could not run"); three services that replace invalid arguments with `{}`.
