# Implementation Plan: Replay a later step of a reply

**Architecture:** a test gets an optional `already_done`: the agent's steps since the caller's lines (its turns, tool
calls, tool results), replayed as recorded after `caller_lines`. The schema says, once, the order in which a replay
feeds the steps (`replay_steps(case)`); both drivers build their model's context from it instead of reading `history`
and `caller_lines` themselves. `draft` cuts the response at the last tool result before the finding; `recorded_response`
starts there. **Spec:** `specs/006-later-step/spec.md`. **Constitution check:** passes. Schema change is additive and
optional (v1 kept, ADR-09); core stays framework-free; drivers still never run a tool.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/cases.py` | `TestCase.already_done: list[Step] \| None = None` (None, so old hashes are unchanged); validator: transcript only, not empty, no caller turn, ends with a tool result, every call answered in it and every result answering a call in it; `replay_steps(case) -> list[Step]`: history, caller lines as caller turns, then `already_done` |
| `regression/draft.py` | `_step_start(call, seq) -> (start, step)` (the reply's start, and its step's: after the last tool result or note since the caller's line, before the finding); `draft` fills `already_done`, refuses a call still waiting for its result; `recorded_response` starts at the step; `recorded_steps` is what `verify` checks `already_done` against (re-check) |
| `adapters/livekit/transcript.py`, `adapters/pipecat/transcript.py` | build the context from `replay_steps` |
| `docs/decisions/ADR-09-later-step.md`, README | the decision; the limit line removed |

## Review focus

1. Content hash of every existing test (examples, tests' fixtures, Saif's drafts) unchanged.
2. A step with parallel calls; results in a different order from the calls.
3. A finding on a tool call vs on agent words after the result; `recorded_response` sees exactly the failing step.
4. Pipecat's context: tool results after caller lines map to OpenAI `tool` messages with the right `tool_call_id`.
5. A finding in the first step must draft exactly as before (no `already_done` key).
