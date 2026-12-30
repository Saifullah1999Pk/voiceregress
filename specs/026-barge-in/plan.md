# Implementation Plan: Replay a barge-in

**Architecture:** mode `barge_in` (schema), with `agent_speech`. A LiveKit driver
(`adapters/livekit/session.py`, `SessionDriver`) builds the project's `AgentSession` from the `session` target,
replaces its audio input and output with a played clip and a real-time silent output, starts it with an agent that
never answers (`StopResponse` on each user turn), says silence for each span, and collects final transcripts.
`judge` and `verify` treat it as an audio test. `draft-audio --over-agent` drafts it from speaking times.
**Spec:** `specs/026-barge-in/spec.md`. **Constitution check:** passes. Core imports no framework (II): schema,
evaluation and regression only learn the mode. Privacy (VII): clips stay out of repositories, as audio tests. Error
vs failure (V). Test-first (VI). ADR-12 adds to ADR-08.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/cases.py`, `schemas/test-case-v1.json` | mode `barge_in`; `Span(from_ms, to_ms)`; `TestCase.agent_speech` |
| `evaluation/checks.py`, `regression/approval.py`, `regression/run.py` | the mode as a hearing test; one at a time; `--listened` |
| `regression/draft.py` | `draft_audio(..., over_agent=True)`; `barge_in_window(call, event_seq) -> (start, end, spans)` |
| `adapters/livekit/session.py` | `SessionDriver(folders, timeout)` |
| `cli/config.py`, `cli/main.py` | `session:` target; `--over-agent`; `MODES`; the driver |
| `docs/decisions/ADR-12-barge-in.md`, `README.md` | the decision; the mode |

## Review focus

1. Real time: the clip and the agent's spans in step; a span past the clip's end; the session's own interruption
   cutting the agent's silence.
2. What was heard: finals before the clip ends, after it, from the agent; interims.
3. The session target: one with an LLM, tools, a turn detector needing models; one already started.
4. Errors: the recogniser failing mid-clip; the session never finalizing; closing the session in every path.
5. Drafting: a line with no speaking times; an agent turn without them; the window when the agent spoke after the line.
