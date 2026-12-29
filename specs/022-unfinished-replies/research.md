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

## Review

The independent review found:
- **Important, Gemini reasons left out still passed.** `CONTINUATION` (the token limit by another name),
  `MISSING_THOUGHT_SIGNATURE`, `OTHER` and any new reason were judged. The rule is now inverted: the judged reasons are
  listed (a normal stop, and a withheld reply: safety, recitation, blocklist, prohibited content, SPII, language,
  model armour, images), and every other stops the replay.
- **Important, the same false pass on other services**, and a README that read as general. An Anthropic or Bedrock
  reply stopped at `max_tokens` (also `model_context_window_exceeded`, `pause_turn`), and an OpenAI-style reply
  stopped for `length`, were judged. Each stream reader now notes its reply's stop, and a cut-off one could not run.
  Its sweep also showed a Bedrock stream that timed out mid-call: Pipecat swallows the timeout, so the reply was
  judged. A stream that breaks off while the replay reads it now could not run on every service. One test of
  Milestone 18 expected such a cut call to be simply not seen; it now expects "could not run", with the reason in it.
- **Minor**: a reply cut off after a whole tool call could not run too (written in the README); an interactions
  stream ending without its completion event stays judged (a README limit); test gaps (a completed interaction, the
  reasons whose removal survived) closed.

## Tests

New tests in `tests/test_pipecat_driver.py` (first build and review), with Pipecat's real `GoogleLLMService` (its stream yielding the SDK's
`GenerateContentResponse`) and `GoogleInteractionsLLMService` (events through its own handling):
- Gemini stopping for `MALFORMED_FUNCTION_CALL`, `MAX_TOKENS` or `UNEXPECTED_TOOL_CALL`: could not run (each was
  judged against `main`);
- `STOP` or `SAFETY`: judged;
- an interaction ending `incomplete` or `failed` with an open call: could not run;
- an interaction ending `requires_action`: judged.

After the review also: Gemini `CONTINUATION`, `MISSING_THOUGHT_SIGNATURE`, `OTHER`, `TOO_MANY_TOOL_CALLS` and
`MALFORMED_RESPONSE` could not run; recitation, blocklist, prohibited content and SPII judged; a completed interaction
with words judged; Anthropic `max_tokens`, `model_context_window_exceeded` and `pause_turn`, Bedrock `max_tokens`
(with an open call and without), OpenAI `length` and a Bedrock timeout mid-call could not run.

Mutations caught: either service not noted, every status or every reason taken as unfinished, the notes ignored, a
judged reason removed, no cut-off stops, a stream's stop not noted (OpenAI-style, Bedrock), a broken stream not
noted.
