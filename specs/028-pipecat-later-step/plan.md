# Implementation Plan: A later step of a reply recorded on Pipecat

**Architecture:** the Pipecat recorder counts `LLMFullResponseStartFrame`s, maps each `FunctionCallInProgressFrame`'s
tool call id to the response it came in, and queues the responses that spoke words (`LLMTextFrame`); each agent item
it writes gets `response`. The importer copies it to the event (`TurnEvent.response`, `ToolCallEvent.response`).
`regression/draft.py` groups a reply's agent events by response when all have one. **Spec:**
`specs/028-pipecat-later-step/spec.md`. **Constitution check:** passes. Core change is plain code over the record
(II); never fills in a guess (an agent event without a number keeps the old rule); test-first (VI). ADR-09 amended.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/calls.py`, `schemas/call-record-v1.json` | `response: int \| None` (≥ 1) on turn and tool-call events |
| `adapters/pipecat/recorder.py` | response numbers on written agent items |
| `adapters/folder.py` | the number kept |
| `regression/draft.py` | `_by_response(call, start, event_seq)`; `draft`, `recorded_steps`, `recorded_response` use it |
| tests | `test_pipecat_recorder.py` (a real pipeline), `test_regression.py` (drafting by response) |

## Review focus

1. Words of two responses written as one message, or a response's words split across messages; words of a response
   cut off; a response with no words.
2. A tool call whose response is unknown (made outside the model: a `FunctionCallFromLLM` the agent's code ran).
3. `already_done` in the record's order matching what the model saw at the failing response.
4. Mixed records: some agent events numbered, some not.
