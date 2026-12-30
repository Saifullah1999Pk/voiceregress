# Tasks: Replay a barge-in on Pipecat

- [x] T001 Research: the spike (Whisper, a real user aggregator, four mute cases) in research.md.
- [x] T002 Tests first (`tests/test_pipecat_barge_in.py`), on a real Pipecat pipeline with a fake recogniser: heard
  with no mute; lost with a mute while the agent speaks; a first-speech mute with the first speech in the clip and
  before it; the target refused (not a list, no recogniser, no user aggregator last); a recogniser error; a turn left
  open past the time limit; the driver chosen by `run`.
- [x] T003 `adapters/pipecat/session.py`: `SessionDriver`.
- [x] T004 `cli/main.py`: the driver for `barge_in` on `pipecat`.
- [x] T005 Tests first, then `regression/draft.py`: a Pipecat recording with speaking times drafts; one without them
  is refused, saying so.
- [x] T006 Mutation checks of the new code.
- [x] T007 Measure with Whisper on the spoken line (free, offline): research.md.
- [x] T008 README, ADR-12 amendment, schema description, `specs/README.md` row (not released).
- [x] T009 Independent review; fixes; scoped re-review.
