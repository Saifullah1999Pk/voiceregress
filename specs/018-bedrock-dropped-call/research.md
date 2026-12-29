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
they do not wait for a stop. Two rules mirror Pipecat:
- When the agent offers no tools, Pipecat offers its placeholder `no_operation` tool and runs none of the reply's
  calls; such a reply's calls are not added.
- Pipecat takes a call only at its block's `contentBlockStop`, so a call whose block never ended (a stream that timed
  out mid-call, which Pipecat swallows) is not added either.

## Review

The independent review found:
- **Important**: the placeholder was recognised by the request's tool list being exactly `["no_operation"]`. With
  Pipecat's prompt caching, a cache point joins that list, so a call Pipecat ignored was added. The rule now asks
  what Pipecat asks: does the agent offer tools. That also fixes the reverse case, an agent whose one real tool is
  named `no_operation`.
- **Minor**: a stream that timed out mid-call (Pipecat swallows the timeout) left a half-written call, which was then
  judged. A Bedrock call now counts only once its block ended.
- **Minor**: no test had words or reasoning around a Bedrock call, and a mutant that crashed on text survived.

## Tests

8 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `AWSBedrockLLMService`; its stream is faked:
- an invalid and a valid call, both seen, and `tool_not_called` fails (against `main`, only the valid one was seen);
- one valid call, seen once;
- the placeholder's reply: no call, with and without prompt caching (and Pipecat's own request offers only
  `no_operation`);
- a real tool named `no_operation`: its dropped call seen;
- a call cut off by a timeout: not seen;
- words and reasoning around the calls: unchanged.

Mutations caught: the placeholder rule gone, the agent's tools not asked, the block end not required or not noted,
the stream not wrapped, argument pieces replaced instead of joined. The AWS SDK joined the development dependencies
only, through Pipecat's `aws` extra.
