# Research: An Anthropic call with invalid arguments is judged, not retried

Measured 2026-12-29 with Pipecat 1.19.0 and the Anthropic SDK 1.17.0, offline.

## The limit

Pipecat's Anthropic service parses the arguments of a reply's last `tool_use` block when the reply stops for its
tools (`json.loads(json_accumulator)`). Invalid arguments raise, and Pipecat pushes an error: "Unknown error occurred:
Unterminated string starting at: line 1 column 9 (char 8)". The replay was "could not run". `voiceregress run` retries
an error twice, so a model asking for a forbidden tool with broken arguments once, and in words on a retry, passed.

## Design

Pipecat attaches the exception to its error frame. The replay's error collector keeps it. When every error of a
replay is a `json.JSONDecodeError` and the model streamed a call whose arguments are not a JSON object, the replay is
judged on what the model streamed: its calls, the broken one kept under Milestone 15's marker, and its words. Any
other error, alone or beside a parse failure, stays "could not run". The failure is told by the exception's type, not
by its text.

## Tests

3 new tests in `tests/test_pipecat_driver.py`:
- Pipecat's real `AnthropicLLMService` with an invalid last call: seen, and `tool_not_called` fails (against `main`,
  the error above);
- a parse failure with no such call streamed: still an error;
- a call asked badly beside another error: still an error.

Mutations caught: the call not required, the parse failure not required, never judged, the exception not kept.
