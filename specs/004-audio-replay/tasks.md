# Tasks: Original-audio replay

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Schema: `AudioClip`, `TestCase.clip`, `heard` and `heard_number`, `Approval.listened`, `Observation.heard`; mode rules; JSON schema regenerated; ADR-08
- [x] T002 Judging `heard` and `heard_number`; `verify` on an audio test uses what was heard on the call (SC-003)
- [x] T003 [US1] `store/audio.py` and `draft_audio`: read, cut and write clips; `draft-audio` command; `approve --listened`
- [x] T004 [US2] `AudioDriver` (LiveKit) and `recogniser` in the configuration; `run` reports each mode apart (SC-002)
- [x] T005 In order-agent: `build_stt` in the replay target
- [x] T006 [LIVE] The 18 December clip: 10 runs on 67bc25c~1, 10 on feat/voiceregress (SC-001); the test for Saif to approve, in `first-voice-test/voice-tests/`
- [x] T007 README, review, findings fixed
