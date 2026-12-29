# Research: A tool call AWS Bedrock dropped is not a pass

Measured 2026-12-29 with Pipecat 1.19.0 and aiobotocore 3.x, offline.

## The limit

Pipecat's Bedrock service parses a tool call's arguments at its `contentBlockStop`. A `JSONDecodeError` is logged
("Failed to parse tool arguments") and the call left out; the reply's other calls run. A real `AWSBedrockLLMService`
whose stream asked for `book_appointment` with `{"day": "Fri` and for `check_availability` gave only the second: a
`tool_not_called` test on `book_appointment` passed.

## Design

As Milestones 15-16: the replay wraps `_create_converse_stream(client, request_params)` on the agent's own service,
and passes its response's `stream` through the stream wrapper with a Bedrock noter (`contentBlockStart` with
`toolUse`; `contentBlockDelta` with `toolUse.input`). Pipecat runs a Bedrock reply's calls whatever it stopped for, so
they do not wait for a stop. One exception mirrors Pipecat. When the conversation holds tool messages but the agent
offers no tools, Pipecat offers its placeholder `no_operation` tool and ignores every call of that reply. A reply
whose request offers only that tool is marked, and its calls are not added.

## Tests

3 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `AWSBedrockLLMService`; its stream is faked:
- an invalid and a valid call, both seen, and `tool_not_called` fails (against `main`, only the valid one was seen);
- one valid call, seen once;
- the placeholder tool's reply: Pipecat's own request offers only `no_operation`, and no call is seen.

Mutations caught: the placeholder rule gone, the stream not wrapped, argument pieces replaced instead of joined. The
AWS SDK joined the development dependencies only, through Pipecat's `aws` extra.
