# Research: A tool call's invalid arguments kept as written

Measured 2026-12-29 with Pipecat 1.19.0, offline.

## The limit

Pipecat's OpenAI Responses services build each tool call in `_process_function_calls(context, function_calls)`.
These are the HTTP and WebSocket services, and Perplexity's, which is built on them. When a call's raw arguments do
not parse, the call gets `{}` and a warning is logged. Google's interactions service builds each call in
`_function_call(context, call)` and keeps the call's first arguments. The call is seen (Milestone 15's limit list), but
not what the model wrote:
- a real `OpenAIResponsesHttpLLMService` streaming `book_appointment` with `{"day": "Fri` gave the call with `{}`;
- the real `GoogleInteractionsLLMService` conversion gave the same.

## Design

The replay wraps those two methods on the agent's own service. Each call they return whose raw arguments do not parse
keeps them under Milestone 15's marker. Valid arguments are untouched. Only Google's interactions service has
`_function_call` in Pipecat 1.19.

## Review

The independent review found nothing critical:
- **Important, the README claimed too much.** It said every call on Pipecat is judged. A Google interactions step left
  open when the interaction ends incomplete or failed, and a Gemini call reported as malformed or cut off by the token
  limit, vanish with only a log line; this predates the milestone. The claim now names the services it covers, and
  these cases are listed as a limit.
- **Minor, "null" was read as no arguments** (`{}`), on every service, against "kept as written". It is now kept, also
  on calls Pipecat handed on, from the model's stream.
- **Minor, calls were paired with their arguments by position.** A subclass that filters calls would shift them. They
  are now paired by the call's id.
- **Minor, test gaps.** Two calls, Google with valid arguments, blank arguments, and a Google test through its own
  event handling are now tested.

## Tests

New tests in `tests/test_pipecat_driver.py`:
- Pipecat's real Responses HTTP service fed SDK events: invalid arguments kept; valid unchanged; "null" kept; blank
  arguments give `{}`; two calls keep their own;
- the real Google interactions service fed events through its own handling: invalid arguments kept (also after
  first arguments); valid unchanged; "null" kept;
- an OpenAI-style call with "null" arguments: kept.

The failing tests failed against `main` with `{}` or the first arguments. Mutations caught: either wrap not keeping
the arguments, never wrapped, valid arguments marked too, pairing by position, no blank guard, "null" as no
arguments, the stream's raw text not used for handed-on calls.
