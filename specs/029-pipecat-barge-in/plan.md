# Implementation Plan: Replay a barge-in on Pipecat

**Architecture:** a Pipecat driver for mode `barge_in` (`adapters/pipecat/session.py`, `SessionDriver`). It builds
the project's processors from the `session` target and runs `[clip, *processors, agent, collector]` in a Pipecat
pipeline: the clip source plays the clip in real time; the agent processor, after the user aggregator, sends the
output transport's speaking frames back (upstream) at the recorded spans (and a moment of speech first when the agent had
spoken before the clip); a watcher before the aggregator notes the recogniser's words and voice-activity frames, the last processor the
caller's turns (`UserStartedSpeakingFrame` / `UserStoppedSpeakingFrame`) and errors; heard is the caller's messages
added to the aggregator's conversation, read before the pipeline is cancelled. `run`
picks the driver by `config.driver`. `draft-audio --over-agent` accepts Pipecat recordings.
**Spec:** `specs/029-pipecat-barge-in/spec.md`. **Constitution check:** passes. The core imports no framework (II);
clips stay out of repositories (VII); error vs failure (V); test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/session.py` | `SessionDriver(folders, timeout)`: `mode`, `blockers(case, target)`, `run(case, target)` |
| `cli/main.py` | `build_driver`: `barge_in` with driver `pipecat` -> this driver |
| `regression/draft.py` | `draft_audio(..., over_agent=True)` for Pipecat recordings; the error for missing times |
| `schema/cases.py`, `schemas/test-case-v1.json` | `agent_first_spoke_before_ms` description: both frameworks |
| `README.md`, `docs/decisions/ADR-12-barge-in.md`, `specs/README.md` | the mode on Pipecat; its limits |

## Review focus

1. Real time: the clip and the agent's frames in step; a span past the clip's end; the moment of speech before.
2. What was heard: messages written before the clip ends, after it; a rewrite of the conversation; a message from the
   agent; the aggregator's own interruption frames.
3. The end: a turn that never closes; a recogniser that transcribes late (Whisper after the speech stops); a mute
   that leaves no turn at all.
4. The session target: not a list, no recogniser, no user aggregator last, processors reused from another run.
5. Errors: an error frame mid-clip; the pipeline not stopping; cancellation in every path.
