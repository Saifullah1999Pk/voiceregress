# ADR-13: The agent's own checks, as pure functions

**Status**: accepted, 2026-12-31. Adds to ADR-03 and ADR-07.

## Decision

A project may name, per tool, a check of a call of it: a function of the arguments the model asked for and the call's
inputs, returning None when the agent's code would take the call, else why it would refuse it. A new kind of check,
`tool_accepted`, passes when the agent called the tool and the check takes every call of it. The rule
`tool_refused` finds a recorded call the agent's code refused (its result a refusal, not an error) and drafts that
test. `verify` and `approve` run the check on the recorded call's own arguments, so a check that takes what the
agent's code refused is not approved. A test whose check is not named, a check that raises or returns something else,
cannot run; arguments that are not valid JSON are refused.

## Why

ADR-03 keeps every tool from running, so no test can place a real order; its cost was that a test judges what the
model asks for, not whether the agent's code takes it. Running the tools again would bring back their side effects
and their state (the menu, the slots left). A pure function the project writes stands in for the part of the tool
that decides, and voiceregress runs only that. The project keeps it in step with the tool; the approval's check on
the recorded call is what catches a check that is not the agent's.
