# Feature Specification: One real failure, end to end

**Feature Branch**: `001-first-failure`
**Created**: 2026-12-21
**Status**: Done, released in 0.1.0 (scope from the engineering plan reviewed with the project's mentor). SC-001 to SC-006 met (research.md)
**Input**: Milestones 0 and 1 of the engineering plan: import a real failed call, identify the problem, convert it
into an approved test, and run that test on its own.

## User Scenarios & Testing

### User Story 1 - Find the problem in a real call (Priority: P1)

A developer imports a recorded call and asks what went wrong in it.

**Independent Test**: import the 18 December call, run `check`, read one finding with its evidence.

1. **Given** a valid call file, **When** it is imported, **Then** it is stored unchanged under its call id.
2. **Given** a file with a missing timezone, a repeated `seq` or an unsupported version, **When** it is imported,
   **Then** it is refused with a message naming the field, and nothing is stored.
3. **Given** a call that is already stored, **When** a different file with the same id is imported, **Then** it is refused.
4. **Given** the 18 December call, **When** it is checked, **Then** there is one finding, at the `confirm_order` with 45.
5. **Given** the 17 December call, **When** it is checked, **Then** there is no finding.

### User Story 2 - Turn the finding into an approved test (Priority: P1)

1. **Given** a finding, **When** a test is drafted, **Then** a readable file holds everything needed to run it.
2. **Given** a draft whose expectations pass on the original call, **When** it is verified, **Then** it is refused.
3. **Given** a draft that fails on the original call, **When** a person approves it, **Then** their name and the
   content hash are recorded.
4. **Given** an approved test, **When** one character of its content changes, **Then** it no longer counts as approved.

### User Story 3 - Run the test on its own (Priority: P1)

1. **Given** an approved test and a configuration file in an otherwise empty folder, **When** it is run, **Then** it
   replays against the configured agent without the call store.
2. **Given** the agent repeats the mistake, **Then** the exit code is 1. **Given** it answers correctly, **Then** 0.
3. **Given** the provider is down or the agent cannot be built, **Then** the exit code is 2, never 1.
4. **Given** a test that is not approved, **When** it is run, **Then** it is not replayed and the exit code is 2.
5. During a replay, none of the agent's tools runs.

### Edge Cases

- The agent replies with nothing at all: the test fails (an agent that does nothing must not pass).
- The agent no longer has the tool an expectation names: the test cannot run (it would pass without testing anything).
- The caller says the number in words ("forty minutes") or as a time ("half an hour").
- Some of several repeats fail and others hit provider errors: a failure was seen, so the result is a failure.
- A file from a newer version has unknown optional fields: they are kept, and a warning names them.

## Requirements

- **FR-001**: Call records (JSON) and test cases (YAML) MUST be versioned and survive a save and reload unchanged.
- **FR-002**: Every refusal MUST name the field and the reason.
- **FR-003**: The core MUST NOT import a framework or an agent under test; a test enforces it.
- **FR-004**: Rules MUST be configured by the project; the core holds no names from any agent's domain.
- **FR-005**: The rule `argument_said` flags a tool argument whose number the caller never said.
- **FR-006**: A replay covers one turn: the recorded conversation, the caller's next lines, the agent's next response.
- **FR-007**: `run` MUST exit 0 when all pass, 1 when any fails, 2 when any could not run and none failed.
- **FR-008**: `run` MUST be able to repeat each test and report the counts and the model used.
- **FR-009**: A record MUST be able to say what is known to be missing from it.

## Success Criteria

- **SC-001**: `check` gives one finding on 20261218-154424 and none on 20261217-123240.
- **SC-002**: `verify` shows the draft fails on the original call.
- **SC-003**: The test runs from a folder holding only the test and the configuration.
- **SC-004**: order-agent as it is today fails the test at least once in 20 runs.
- **SC-005**: After a fix in order-agent, the same unedited test passes 20 of 20 runs.
- **SC-006**: The rule's false alarms on order-agent's other saved calls are counted and published.

If SC-004 is not met, the replay does not reproduce the failure and work stops.

## Assumptions

- Transcript replay only. Audio replay, a live recorder, Pipecat, redaction and more rules come later.
- order-agent keeps its own exporter and the function that builds its agent; this package never imports it.
