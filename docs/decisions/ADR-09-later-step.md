# ADR-09: Replay a later step of a reply

**Status**: accepted, 2026-12-22. Adds to ADR-01 and ADR-02.

## Decision

A transcript test may hold `already_done`: what the agent did after the caller's lines and before the failing step, in
the same reply (its words, tool calls, and their recorded results), ending with a tool's result. A replay gives the
model the history, the caller's lines and then `already_done`, and judges its next step. `draft` fills it when a finding
comes after a tool's result; it refuses a step taken while one of the agent's tool calls still had no result.

The field is optional and left out when empty, so the schema stays version 1 and every earlier test keeps its hash.

## Why

The agent's earlier steps in the reply are facts of the call, like the history: the test is about the step after them.
Asking the model to redo them would test them again and let a different earlier step hide or create the failure. On
order-agent's saved calls 20 of 163 findings were in a later step, 4 of 7 `total-again` ones among them.

Gemini 3 refuses a function call of the current turn that carries no thought signature, and a recording keeps none, so
the replayed turn's calls are sent with Google's placeholder (`skip_thought_signature_validator`): Pipecat's Gemini
adapter does so itself, the LiveKit driver does it for LiveKit's Google plugin.
