# Research: A reply the model never finished could not run

Measured 2026-12-29 with Pipecat 1.19.0, offline.

## The limit

Two of Pipecat's Google services only log a reply that never finished:
- `GoogleLLMService._handle_finish_reason` logs any unusual stop ("response incomplete, the model stopped for …").
- `GoogleInteractionsLLMService._handle_event` logs an interaction that ended with another status than `completed` or
  `requires_action`.

With a malformed function call there is no call part, and an interaction step still open is never handed on. The replay
judged a reply with no call:
- Pipecat's real Gemini service fed a chunk stopping for `MALFORMED_FUNCTION_CALL` with the words "Let me" was judged
  as "Let me" with no call.
- The real interactions service with an open call and `incomplete` or `failed` was judged with no call.

## Design

Those two methods are wrapped on the agent's own service. These stops are noted, and a reply with a note is "could not
run", naming the reason:
- Gemini: `MALFORMED_FUNCTION_CALL`, `UNEXPECTED_TOOL_CALL`, `TOO_MANY_TOOL_CALLS`, `MALFORMED_RESPONSE` and
  `MAX_TOKENS`;
- interactions: any end status other than `completed` and `requires_action`.

Other stops stay judged: a normal stop, and safety or recitation blocks, where the agent really says nothing in
production too. "Could not run" is retried as any error; a model that keeps failing so shows it in every repetition.

## Tests

8 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `GoogleLLMService` (its stream yielding the SDK's
`GenerateContentResponse`) and `GoogleInteractionsLLMService` (events through its own handling):
- Gemini stopping for `MALFORMED_FUNCTION_CALL`, `MAX_TOKENS` or `UNEXPECTED_TOOL_CALL`: could not run (each was
  judged against `main`);
- `STOP` or `SAFETY`: judged;
- an interaction ending `incomplete` or `failed` with an open call: could not run;
- an interaction ending `requires_action`: judged.

Mutations caught: either service not noted, every status or every reason taken as unfinished, the notes ignored.
