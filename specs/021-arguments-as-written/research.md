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

## Tests

3 new tests in `tests/test_pipecat_driver.py`:
- Pipecat's real Responses HTTP service fed SDK events, with invalid arguments (kept) and with valid ones (unchanged);
- the real Google interactions service's own conversion (kept).

Both failing tests failed against `main` with `{}`. Mutations caught: either wrap not keeping the arguments, never
wrapped, valid arguments marked too. With this, the README lists no tool-call limit on Pipecat.
