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
each parallel tool call as its own message with its result, and a reply's words after its calls. `draft` refuses a later
step from such a recording; a recorder that writes a reply's steps in order would lift this. (Milestone 28: the Pipecat
recorder writes, with each step, the request to the model at which it first was in the context; when every event of a
reply has one, `draft` takes the answer the failing step was part of, gives what the model had read by then, and gives
earlier answers as the model gave them: words, calls, then what it read next.)

`argument_said` can take a number from a tool's result as given (`from_tools: true`): in a later step the agent may
pass on a total its tool worked out a moment before. It is off by default: a tool that lists the free times has not
chosen one for the caller (the clinic example's failure, which counting tool results by default hid).

## Why

The agent's earlier steps in the reply are facts of the call, like the history: the test is about the step after them.
Asking the model to redo them would test them again and let a different earlier step hide or create the failure. On
order-agent's saved calls 20 of 163 findings were in a later step, 4 of 7 `total-again` ones among them.

Gemini 3 refuses a function call of the current turn that carries no thought signature. When this was decided a
recording kept none, so the replayed turn's calls are sent with Google's placeholder (`skip_thought_signature_validator`):
Pipecat's Gemini adapter does so itself, the LiveKit driver does it for LiveKit's Google plugin. Since Milestone 7 a
recording keeps the signatures and the replay sends them ([ADR-10](ADR-10-notes.md)); the placeholder is for a call
with none. The plugin keeps signatures in a private store (`_thought_signatures`), found also inside a wrapper
(`models`, a fallback adapter's `_llm_instances`); after a rename of that store it is not found, and Gemini then refuses
the replay: a test that could not run, never a wrong pass.

Afterwards (re-check, 2026-12-24): `already_done` may also end with a note of the agent's code (ADR-10); a tool that
raised is replayed as an error (`raised`), not as an answer; the agent's words and the calls of one step are one message
of the model, as on the call; and `verify` refuses a test whose `already_done` no longer lists the agent's steps before
the failing one, since the replay would judge another step.

A test about a later step keeps checking the context of the call even when a fixed agent would never reach it (it
might not call the earlier tools at all). The first step has its own test when it failed too.
