# Feature Specification: A core others can trust

**Feature Branch**: `002-trusted-core`
**Created**: 2026-12-22
**Status**: Done, released in 0.1.0 (Milestone 2 of the engineering plan reviewed with the project's mentor). SC-001 to SC-005 met (research.md)
**Input**: the path built for the first failure must also work for failures it was not designed around, and a call
must not carry phone numbers or addresses into the store.

## The second failure

In calls 20261218-154424 (event 29) and 20261217-123240 (event 36) the agent calls `confirm_order` before it has told
the restaurant its address and phone number, although its instructions say to give them first. Replayed 20 times each
against order-agent as it is, both failed 20 of 20.

## User Scenarios & Testing

### User Story 1 - Find other kinds of mistakes (Priority: P1)

1. **Given** a rule that a tool needs something first, **When** the agent calls it without having said the required
   words, or before another tool has succeeded, **Then** there is a finding at that call.
2. **Given** a phrase the agent must never say, **When** it says it, **Then** there is a finding at that line.
3. **Given** a question the caller has answered, **When** the agent asks it again, **Then** there is a finding there.
4. **Given** a pattern that is not a valid regular expression, **Then** the configuration is refused, naming it.
5. **Given** the second failure, **When** it goes from check to an approved test, **Then** schema, store and
   regression need no change for it.

### User Story 2 - Keep personal data out of the store (Priority: P1)

1. **Given** a call with phone numbers in lines, tool arguments, results or inputs, **When** it is imported, **Then**
   each is replaced by a label, the same number always by the same label, and the record says what was replaced.
2. **Given** a pattern for addresses in the configuration, **Then** its matches are replaced too.
3. Prices, quantities, times and dates stay as they were.
4. **Given** a call with audio, **Then** the user is told that the audio was not changed.

### User Story 3 - Block an edited test (Priority: P1)

Already built in 001: one changed character cancels the approval, and `run` exits with 2. It stays covered.

### Edge Cases

- The tool that must come first was called but refused: it does not count. Its result is missing: it counts, because
  the record cannot show that it failed.
- The record holds no agent lines: nothing is said about what the agent never said.
- Curly quotes, line breaks and capitals in a line do not hide a phrase.
- A phone number read out digit by digit, or in words, or with "double".
- Two rules of one kind fire on the same event: each gets its own test file.

## Requirements

- **FR-001**: Rules `required_first`, `never_say` and `asked_again`, configured in `voiceregress.yaml`.
- **FR-002**: A rule MAY have a `name`; it appears in findings and test files.
- **FR-003**: A pattern is a regular expression, searched without regard to capitals; it MUST be checked when loaded.
- **FR-004**: The check `not_said` fails when the agent's words match its pattern.
- **FR-005**: `import` MUST replace phone numbers unless the configuration turns that off, before anything is written.
- **FR-006**: `import` MUST print what it replaced, and the record MUST list it among its gaps, without the originals.

## Success Criteria

- **SC-001**: The second failure goes from import to approved test with no change to schema, store or regression.
- **SC-002**: order-agent fails that test before a fix; the same unedited test passes 20 of 20 after it.
- **SC-003**: The first failure's test still passes 20 of 20 with both fixes in.
- **SC-004**: Every rule has a counted, published number of false alarms on order-agent's saved calls.
- **SC-005**: Importing the real calls with redaction leaves no phone number or address in the store, and `check`
  gives the same findings as without it.

## Not in this feature

- order-agent's CI: it needs an installable voiceregress, so it waits for the decision on the repository. (Built
  later, in order-agent's own repository.)
- Finding names, or addresses without a pattern, and changing audio.
