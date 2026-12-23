# ADR-09: Replay a later step of a reply

**Status**: accepted, 2026-12-22. Adds to ADR-01 and ADR-02.

## Decision

A transcript test may hold `already_done`: what the agent did after the caller's lines and before the failing step, in
the same reply (its words, tool calls, and their recorded results), ending with a tool's result. A replay gives the
model the history, the caller's lines and then `already_done`, and judges its next step. `draft` fills it when a finding
comes after a tool's result; it refuses a step taken while one of the agent's tool calls still had no result.

The field is optional and left out when empty, so the schema stays version 1 and every earlier test keeps its hash.

A release that does not know the field would replay the first step and judge it: it keeps the unknown field, so the
hash still matches. Hence, from this release on, a test with a field the release does not know is not approved and not
run (exit 2, upgrade). Release 0.1.0 cannot be changed; the README says a later-step test needs 0.2.

A recording may say its steps within a reply are not in order (`steps_in_order: false`). Pipecat's are not: it keeps
each parallel tool call as its own message with its result, and a reply's words after its calls. `draft` refuses a
later step from such a recording; a recorder that writes a reply's steps in order would lift this.

`argument_said` can take a number from a tool's result as given (`from_tools: true`): in a later step the agent may
pass on a total its tool worked out a moment before. It is off by default: a tool that lists the free times has not
chosen one for the caller (the clinic example's failure, which counting tool results by default hid).

## Why

The agent's earlier steps in the reply are facts of the call, like the history: the test is about the step after them.
Asking the model to redo them would test them again and let a different earlier step hide or create the failure. On
order-agent's saved calls 20 of 163 findings were in a later step, 4 of 7 `total-again` ones among them.

Gemini 3 refuses a function call of the current turn that carries no thought signature, and a recording keeps none, so
the replayed turn's calls are sent with Google's placeholder (`skip_thought_signature_validator`): Pipecat's Gemini
adapter does so itself, the LiveKit driver does it for LiveKit's Google plugin. That plugin keeps signatures in a
private store (`_thought_signatures`); behind a wrapper (a fallback adapter) or after a rename it is not found, and Gemini
then refuses the replay: a test that could not run, never a wrong pass.

A test about a later step keeps checking the context of the call even when a fixed agent would never reach it (it
might not call the earlier tools at all). The first step has its own test when it failed too.
