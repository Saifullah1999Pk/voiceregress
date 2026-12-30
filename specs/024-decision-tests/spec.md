# Feature Specification: Follow a mishearing into the agent's decision

**Feature Branch**: `024-decision-tests`
**Created**: 2026-12-30
**Status**: Draft (Milestone 24)
**Input**: The first item of the README's "What it does not do yet". An audio test judges what the recogniser heard; a
transcript test judges what the agent did with the words the call heard. Nothing joins them: when the recogniser
mishears ("chicken tikka" as "chicken pickup"), no test says whether the agent then ordered the wrong dish, and no
test notices when a new recogniser, or a new prompt, changes that.

## User Scenarios & Testing

### User Story 1 - The agent's step after what was heard (Priority: P1)

A developer drafts a test from a caller line that has a clip, and asks to follow it into the agent's reply. A run plays
the clip into the agent's recogniser, gives what it heard to the agent as the caller's line, and judges the agent's step
against what the caller really said.

1. **Given** a recogniser that mishears and an agent that orders what it heard, **When** the test runs, **Then** it
   fails, saying what was heard and what the agent did.
2. **Given** a recogniser that hears right, or an agent that asks again instead of ordering, **Then** it passes.
3. **Given** a recogniser that hears nothing, **Then** it fails ("heard nothing"): the agent has nothing to answer.
4. **Given** a recogniser or an agent that cannot run, **Then** the test could not run, saying which one.

### User Story 2 - Approval (Priority: P1)

`verify` judges the test on the call: the line as the call heard it, and the agent's reply on the call. `approve`
needs `--listened`.

## Requirements

- **FR-001**: A test case in a third mode, `audio_then_agent`, schema version 1: a clip, exactly one caller line (what
  the caller really said), the history before it, at least one check of what the agent did, and optionally `heard`
  and `heard_number`. It takes no `already_done`.
- **FR-002**: A run plays the clip into the recogniser the project names (`recogniser`), then replays the history and
  what was heard to the agent (`target`), and judges the agent's first step. Checks of what the agent did are judged
  against what the caller really said; hearing checks against what was heard. A reason from the agent's step says
  what was heard.
- **FR-003**: Heard nothing: a failure, the agent is not run. The recogniser's or the agent's error: could not run,
  naming which. Errors are retried, never a wrong answer. These tests run one at a time, as audio tests do.
- **FR-004**: `run` reports them apart from transcript and audio tests, with their own count.
- **FR-005**: `draft-audio ... --then` drafts one: `argument_said` rules check the call with that line as the caller
  said it, the other rules the call as it went, and the problems they find in the agent's first step after the line
  are its checks; the hearing checks are then
  optional. No such problem, a line the caller went on from before the agent answered, a note of the agent's code
  before its answer, a line it never answered, or a tool call before the line without its result: refused, saying why.
  (Changed in review: `--then N` took a finding of the call as heard, where an agent that did what it misheard
  looks right.)
- **FR-006**: `verify` judges the line as heard on the call and the agent's reply on the call, and finds the test
  useful only when the agent's step fails there (only the hearing failing: an audio test); `approve` needs
  `--listened`, and the run refuses an approval without it.
- **FR-007**: An older release refuses the mode (could not run). Transcript and audio tests are unchanged.
- **FR-008**: The README describes the mode and no longer lists the limit; ADR-11 records the decision.

## Success Criteria

- **SC-001**: With fake recogniser and agent drivers (unit tests, no network): a mishearing the agent acts on fails;
  a right hearing, or an agent that asks again, passes; heard nothing fails; either side's error could not run.
- **SC-002**: On a stored call, `draft-audio --then` writes a test that `verify` finds failing, and `approve` and
  `run` accept it (CLI tests with fake drivers).
- **SC-003**: The real Pipecat and LiveKit drivers, as the CLI builds them, run such a test offline with fake
  services: what the fake recogniser heard reaches the fake model.
- **SC-004**: Every earlier test passes unchanged.

## Assumptions

- The clip holds one caller line, the one the agent answered; the agent's reply is judged from its first step.
- The decision is judged against what the caller said, written by the person who listened, as in an audio test.
