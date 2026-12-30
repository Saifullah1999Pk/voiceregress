# Implementation Plan: Follow a mishearing into the agent's decision

**Architecture:** a third mode, `audio_then_agent`. A framework-free driver in `regression/chain.py` composes the
project's audio driver (with the recogniser target) and transcript driver: it plays the clip, then replays the test
with what was heard as the caller's line, and returns one observation holding both. `evaluation/checks.py` judges
hearing checks on what was heard and the others on the agent's step, against what the caller really said.
**Spec:** `specs/024-decision-tests/spec.md`. **Constitution check:** passes. The core imports no framework (II):
the chain only composes `ReplayDriver`s. Privacy (VII): the clip stays out of the repository as for audio tests.
Failure is not error (V): heard nothing fails, a driver's error could not run. Test-first (VI). ADR-11 adds to ADR-08.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/cases.py` | `mode` gains `audio_then_agent`; `_fits_its_mode`: clip, one caller line, an agent check, no `already_done`; `CLIP_MODES` |
| `schema/contracts.py` | `ReplayDriver.mode` gains the mode |
| `schema/json/test-case-v1.json` | regenerated |
| `regression/chain.py` | `ThenAgentDriver(listen: ReplayDriver, recogniser: Target, answer: ReplayDriver)` |
| `evaluation/checks.py` | `judge` for the mode |
| `regression/draft.py` | `draft_audio(..., then: Finding \| None)`; `answer_to(call, event_seq) -> Observation` |
| `regression/approval.py` | `verify`, `approve`, `is_approved` for the mode |
| `regression/run.py` | clip modes run one at a time |
| `cli/main.py` | `MODES`; `_run` builds the chain; `draft-audio --then N` |
| `docs/decisions/ADR-11-audio-then-agent.md`, `README.md` | the decision; the mode; the limit removed |
| tests | `test_schema.py`, `test_evaluation.py`, `test_regression.py`, `test_cli.py`, `test_pipecat_driver.py` |

## Review focus

1. A hearing result standing in for a decision, or the other way round (ADR-08).
2. The decision judged against what was heard instead of what was said (a misheard number taken as said).
3. The agent run on nothing, or a recogniser error taken as a failure.
4. A draft that replays a different step than the one the finding is about.
5. Transcript and audio tests changed in any way.
