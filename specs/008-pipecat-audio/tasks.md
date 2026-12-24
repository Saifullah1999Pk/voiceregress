# Tasks: Original-audio replay on Pipecat

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 [US1] `adapters/pipecat/audio.py` and the driver choice in `cli/main.py` (SC-001, SC-003)
- [x] T002 order-agent: `heads/voice/replay_target.build_stt`
- [x] T003 [US2] [LIVE] Saif's two audio tests on the Pipecat head, two Whisper models, 10 runs each (SC-002)
- [x] T004 README, review, findings fixed

## Phase 1: Convergence (2026-12-24)

A converge pass, an independent review run offline with fake recognisers on Pipecat 1.19, and small breaks of the
driver (38, then 29 on the re-checked driver). Each task: the test first, seen failing (or catching the break it
names), then the code.

- [x] T005 [US1] A segmented recogniser is waited for until its own transcription has ended and its words have arrived, at most the time limit; the pipeline is then cancelled and given at most 10 s to stop: one that never answers, answers late, or fails to start could not run per US1.2, SC-001, constitution V (bug: it hung, a late answer counted, a start failure was a failed test)
- [x] T006 [US1] A final marked finalized ends the line after a short quiet that a later final restarts, as Google and Azure mark every final per US1.2, edge case "several finals" (bug: the first final ended it)
- [x] T007 [US1] The sample-rate blocker refuses only a segmented service, which buffers the clip as it comes; a streaming one resamples it per edge case "a rate the recogniser does not take" (bug: every fixed rate was refused)
- [x] T008 [US1] Pinned: trimmed and empty finals, an error sent downstream, 8 kHz and stereo clips whole at their own rate, the last frame padded, the model's name, a run-time build failure, every blocker, the configured time limit, the quiet timings, a pipeline that does not stop, a word that arrives after the transcription has ended (unpinned)
- [x] T009 `docs/new-agent.md`, README and plan say what the Pipecat audio driver takes and how it waits (doc)
- [x] T010 [US1] Second review: a Whisper word still on its way at the time limit and a pipeline that fails could not run (at once for the latter, with its error); a streaming line finalized with no words heard nothing, as on LiveKit per US1.2, SC-001 (minor bugs)
