# Tasks: An audio test's clip plays at the speed it was spoken

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Stand-in for LiveKit's gateway client; test that both lines of a two-line clip are heard (fails today)
  (SC-001, User Story 1)
- [x] T002 Paced push with an injected clock and sleep; tests for the pacing and the half second after (FR-001)
- [x] T003 The time limit counted from the end of the clip; a failure while the clip plays stops the run at once
  (FR-002, User Story 2, Edge Cases)
- [x] T004 README: audio tests take as long as their clip; "Version 0.3" (FR-005)
- [x] T005 Live runs through LiveKit's gateway with voiceregress's driver: AssemblyAI and Cartesia on the joined
  clip, 3 each; Saif's two approved tests 3 each; `research.md` (SC-002, SC-003)
- [ ] T006 `git diff` of schema/store/evaluation/regression empty (SC-004); independent review; fixes; PR
