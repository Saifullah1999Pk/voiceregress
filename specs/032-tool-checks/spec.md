# Feature Specification: The agent's own checks on a tool call

**Feature Branch**: `032-tool-checks`
**Created**: 2026-12-31
**Status**: Draft (Milestone 32)
**Input**: The README's "not yet" list: "Run the agent's own checks on a tool call. It tests what the model asks for."
Tools are never run (ADR-03), so a test passes when the model calls a tool the agent's code would refuse.

## User Story 1 - A call the agent refuses (Priority: P1)

The agent's code refused a delivery time under 30 minutes, and the call went on badly. A test drafted from that call
replays the caller's lines and judges the model's new call with the project's own check of the tool: it fails while
the model still asks for a time the code refuses, and passes once it asks for one the code takes.

## Requirements

- **FR-001**: `tool_checks` in `voiceregress.yaml`: tool name to `package.module:function`, a function of the call's
  arguments and the call's inputs returning None or why the code would refuse it.
- **FR-002**: Check kind `tool_accepted` (tool): the agent called the tool, and the check takes every call of it.
  A check not run never passes. Arguments that are not valid JSON are refused.
- **FR-003**: Rule `tool_refused` (tool): a recorded call of the tool whose result is a refusal (ok false, not
  raised); its finding drafts a `tool_accepted` test at the call.
- **FR-004**: `run` runs the checks on each replay's calls before judging; a test whose check is not named cannot run
  and its model is not called; a check that raises or returns other than None or text cannot run. `verify` and
  `approve` run them on the recorded call's own calls.
- **FR-005**: README, ADR-13, the schema.

## Success Criteria

- **SC-001**: A test drafted from a refused call fails on the recorded call (verify), fails on a replay the check
  refuses and passes on one it takes.

## Review

0 critical, 5 important, 8 minor. Fixed: approval needed only some expectation to fail on the call, so a check that
takes everything was approved; the test now keeps the refused arguments (in its hash), approval needs the check to
refuse them and a call in the recorded step, and `run` checks again before it asks the model, so an edited check
cannot pass the caught call. A check that exits is an error, not the run's exit code. `raised: true` counts tools that
refuse by raising (LiveKit's `ToolError`). Not calling the tool passes unless `called`, since telling the caller is
often right. Only the checks the tests need are loaded; checks get copies. The README says what counts as a refusal
and that checks see redaction labels. Accepted: parallel refused calls in one step give a test each.

Re-review: 0 critical, 1 important, 3 minor. Fixed: `refused` is required and must be the arguments of a call of the
tool in the recorded step that the check refuses, so a test edited to drop or change them is not approved; refused
arguments that were not valid JSON stay refused, as a replay's are. The README says a reply that only claims the call
passes without `called: true`. Accepted: one broken check a test needs stops that run.
