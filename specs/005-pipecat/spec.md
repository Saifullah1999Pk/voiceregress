# Feature Specification: Pipecat, and an agent that is not order-agent

**Feature Branch**: `005-pipecat`
**Created**: 2026-12-22
**Status**: Done, released in 0.1.0 (Milestone 5 of the engineering plan). Publishing waited on the decisions on the
repository and the name; they were made on 2026-12-22 and 0.1.0 went out that day. SC-001 to SC-003 met (research.md); re-checked 2026-12-24 (T008-T015)
**Input**: show that the core knows no framework and no agent. Everything so far was proven on order-agent over
LiveKit; a second framework and a second agent must go the whole way without changing the core.

## User Scenarios & Testing

### User Story 1 - Record a Pipecat call (Priority: P1)

1. **Given** a Pipecat pipeline task with the recorder added, **When** a call ends, **Then** a folder holds the
   conversation as the model saw it (lines, tool calls, results) and the caller's audio, and `import` reads it like a
   LiveKit recording.
2. **Given** the recorder fails at any point, **Then** the call goes on, and the folder says what went wrong.

### User Story 2 - Replay a Pipecat agent's decision (Priority: P1)

1. **Given** a transcript test and a project that builds its Pipecat agent's model and context, **When** it runs,
   **Then** the agent's own model gets the conversation up to the failure and its next step is judged.
2. The agent's tools never run; the tool calls the model asks for are recorded.

### User Story 3 - A second agent, start to finish (Priority: P1)

1. **Given** an example agent that is not order-agent (a clinic's booking line), **When** a recorded call of it goes
   wrong, **Then** the same commands take it from the folder to an approved test, the test fails on the unfixed agent
   and passes on the fixed one.
2. A guide says how to plug in a new agent.

### Edge Cases

- A Pipecat frame passes many processors: each line and each audio frame is written once.
- Tool calls the model made in parallel, and a tool call with no result.
- The model's context is replaced or trimmed during the call.
- A model that answers with text and tool calls in one step.

## Requirements

- **FR-001**: No change to `schema`, `store`, `evaluation` or `regression` for Pipecat or for the second agent.
- **FR-002**: The recorder never raises into the pipeline; nothing is sent anywhere.
- **FR-003**: The replay never runs a tool.
- **FR-004**: Unit tests use no network and no model.
- **FR-005**: The example agent uses only free services.

## Success Criteria

- **SC-001**: `git diff` of `src/voiceregress/{schema,store,evaluation,regression}` over this milestone is empty.
- **SC-002**: The example agent's failure: the unfixed agent fails its approved test in most of 10 runs; the fixed agent
  passes 10 of 10.
- **SC-003**: A Pipecat recording is imported with no exporter, as a LiveKit one is.

## Assumptions

- Pipecat 1.17 (the version order-agent uses). Its model services announce tool calls before running them, and every
  service reaches its tools through one method; the replay replaces that method on its own copy of the service.
  (Pipecat 1.19 added a second path, for extensions; every path ends in one last method, which is replaced too.)
- The example agent's calls are made with a simulated caller in text (no audio); the recorder's audio path is tested
  with frames.
