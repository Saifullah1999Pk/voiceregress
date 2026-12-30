# Research: An interaction whose stream never says it ended could not run

Measured 2026-12-30 with Pipecat 1.19.0, offline.

## The limit

Pipecat's Google interactions service reads its events in `_process_context` and hands on calls whose step stopped.
`interaction.completed` says how the interaction ended (Milestone 22 makes any end but `completed` or
`requires_action` "could not run"). A stream that stops before it raises nothing and logs nothing. Pipecat's real
service fed two streams that stop early:
- a call's start and arguments: judged with no call, so a `tool_not_called` test passed;
- words: judged as those words.

## Design

The `_handle_event` wrap of Milestone 22 also counts the events and notes the end. After the reply, events but no end
add "the interaction's stream ended without saying how it ended", which makes the replay could not run. When Pipecat
already reported an error (an `error` event, a timeout), the error is shown instead, as it says why the stream
stopped.

## Tests

4 new tests in `tests/test_pipecat_driver.py`, with Pipecat's real `GoogleInteractionsLLMService` fed events through
its own handling:
- an open call with no end: could not run;
- words with no end: could not run;
- an error event: the error;
- a completed interaction (Milestone 22's test): judged.

Both "no end" tests failed against `main`. Mutations caught: never checked, checked despite an error, the end never
counted. With this the README lists no unfinished-reply limit on Pipecat.
