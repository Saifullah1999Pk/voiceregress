# Research: An Anthropic call with invalid arguments is judged, not retried

Measured 2026-12-29 with Pipecat 1.19.0 and the Anthropic SDK 1.17.0, offline.

## The limit

Pipecat's Anthropic service parses the arguments of a reply's last `tool_use` block when the reply stops for its
tools (`json.loads(json_accumulator)`). Invalid arguments raise, and Pipecat pushes an error: "Unknown error occurred:
Unterminated string starting at: line 1 column 9 (char 8)". The replay was "could not run". `voiceregress run` retries
an error twice, so a model asking for a forbidden tool with broken arguments once, and in words on a retry, passed.

## Design

Pipecat attaches the exception to its error frame, and the replay's error collector keeps it. The replay is judged on
what the model streamed only when every error is a `json.JSONDecodeError` whose text (`doc`) is exactly the
arguments of the last call of an Anthropic reply that stopped for its tools: the very string Pipecat parsed. Then it is
judged on the reply's calls, the broken one kept under Milestone 15's marker, and on its words. Any other error stays
"could not run": alone, beside a parse failure, or sent downstream.

## Review

The first build judged a replay whenever all errors were JSON errors and some call had the marker. The independent
review found that this was too broad:

- **Important**: on an OpenAI-style service, a stream broken mid-call made the SDK raise a `JSONDecodeError`. That is
  a proxy's error text, not JSON, and it is an outage. The half-streamed call had the marker, so the outage was
  judged, and `tool_called` passed. Only Pipecat's Anthropic service lets a parse of tool arguments escape, so the
  rule now asks for the exact text Pipecat parsed.
- **Minor**: an error sent downstream added no exception, so it could be masked; it now always counts as an error.
- **Minor**: mutants survived: `all` changed to `any`, the words blanked. Tests now cover both.

## Tests

7 new tests in `tests/test_pipecat_driver.py`:
- Pipecat's real `AnthropicLLMService` with an invalid last call: seen, and `tool_not_called` fails (against `main`,
  the error above). The words before it are kept.
- Still errors:
  - a parse failure with no such call streamed;
  - a call asked badly beside another error;
  - an invalid last call beside a quota error;
  - an invalid last call beside an error sent downstream;
  - an OpenAI stream broken mid-call.

Mutations caught: the exact text not required, `all` changed to `any`, the downstream error not recorded, the first
call taken instead of the last, never judged, the exception not kept. Close to equivalent and left: the `tool_use`
stop check, because without it Pipecat parses nothing that could raise.
