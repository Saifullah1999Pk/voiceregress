# Feature Specification: Tested on every supported version, and on random inputs

**Feature Branch**: `034-test-matrix`

**Created**: 2026-12-31

**Status**: Draft (Milestone 34; approach chosen by Saif 2026-12-31: a version matrix and randomised tests)

**Input**: User description: "More extensive testing: (A) run the suite on the oldest supported versions of Pipecat
and LiveKit and the newest in range, besides the locked ones; (B) randomised tests on the riskiest code, phone
redaction and the schema. Free and offline."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - It works on the version a user has (Priority: P1)

A developer installs voiceregress next to their agent's own Pipecat or LiveKit, any version in the range voiceregress
says it supports. Every check voiceregress makes is the same there as on the versions it was built with.

**Why this priority**: the suite only ever ran on the versions in the lock file. A run on the oldest supported
versions (Pipecat 1.17.0, LiveKit 1.9.0) found a test that cannot pass there, because it assumes a LiveKit option
1.9.0 does not have (the code already handles its absence); a newer LiveKit (1.9.7) than the locked one is out.

**Independent Test**: the suite passes with the oldest supported versions and with the newest in range.

**Acceptance Scenarios**:

1. **Given** a change to voiceregress, **When** its checks run, **Then** the suite also runs with the oldest supported
   versions and with the newest in range, and each result shows on the change.
2. **Given** a new release of Pipecat or LiveKit in range that breaks voiceregress, **Then** the newest-versions run
   says so, without blocking changes that did not cause it.
3. **Given** the oldest supported versions, **Then** every test passes; a check of something the version lacks is
   left out there, the test saying why.

### User Story 2 - Redaction and the schema hold on inputs nobody wrote (Priority: P1)

Phone numbers are taken out of calls before they are stored, and calls and tests are saved and read back. Both are
checked on thousands of generated inputs, not only the examples written so far.

**Why this priority**: most of the leaks reviews found were in redaction, each on a writing nobody had thought of.

**Independent Test**: the randomised checks pass, and each fails when the property it checks is broken on purpose.

**Acceptance Scenarios**:

1. **Given** a valid phone number of a supported country written in any of the common ways, inside ordinary text,
   **When** a call holding it is redacted, **Then** none of the number's digits are left in the text.
2. **Given** a call already redacted, **When** it is redacted again, **Then** nothing changes.
3. **Given** one number written several ways in a call, **Then** every writing gets the same label.
4. **Given** a generated call record or test case, **When** it is saved and read back, **Then** it is the same.

### Edge Cases

- A test that checks something a supported version lacks: that check is left out there, the test saying why.
- A randomised check that finds a real leak: the leak is fixed (or, if a deliberate trade-off already in the README,
  the case is excluded with that reason), never the check loosened silently.
- The newest versions change between runs: a failure there names the versions it ran on.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Every change's checks also run the suite on the oldest supported versions (Pipecat 1.17.0, LiveKit
  1.9.0) and on the newest in range; the newest run does not block a change.
- **FR-002**: The suite passes on the oldest supported versions; a check of something a version lacks is left out
  there, with the reason in the test, never passed silently.
- **FR-003**: Randomised checks of redaction: no digits of a valid number left, redacting twice changes nothing, one
  label per number however it is written.
- **FR-004**: Randomised checks of the schema: a call record and a test case survive a save and read back.
- **FR-005**: Free and offline: the new tool is a development dependency only, and the checks need no network.
- **FR-006**: Every real problem a randomised check finds is fixed with a test of its own, or documented if it is a
  trade-off the README already names.

## Success Criteria *(mandatory)*

- **SC-001**: The suite passes on three sets of versions: the oldest supported, the locked ones, and the newest in range.
- **SC-002**: Each randomised check runs at least a few hundred generated cases on every run, and fails when its
  property is broken on purpose.
- **SC-003**: No new runtime dependency for users.

## Assumptions

- Python 3.12 and 3.13 stay the supported versions; the extra runs use one of them each.
- The supported ranges stay as declared (Pipecat 1.17 to below 2, LiveKit 1.9 to below 2).
