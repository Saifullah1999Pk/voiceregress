# ADR-03: Tools are captured, not run

**Status**: accepted, 2026-12-21

## Decision

The driver asks the agent's model for its next step with the agent's own prompt and tools, records the tool calls it asks for, and stops. No tool code is executed.

## Why

No real order can be placed by a test, and a test does not depend on the agent's internal state. The cost: the agent's own checks on a tool call are not exercised.
