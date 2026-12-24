# Tasks: Original-audio replay

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Schema: `AudioClip`, `TestCase.clip`, `heard` and `heard_number`, `Approval.listened`, `Observation.heard`; mode rules; JSON schema regenerated; ADR-08
- [x] T002 Judging `heard` and `heard_number`; `verify` on an audio test uses what was heard on the call (SC-003)
- [x] T003 [US1] `store/audio.py` and `draft_audio`: read, cut and write clips; `draft-audio` command; `approve --listened`
- [x] T004 [US2] `AudioDriver` (LiveKit) and `recogniser` in the configuration; `run` reports each mode apart (SC-002)
- [x] T005 In order-agent: `build_stt` in the replay target
- [x] T006 [LIVE] The 18 December clip: 10 runs on 67bc25c~1, 10 on feat/voiceregress (SC-001); the test for Saif to approve, in `first-voice-test/voice-tests/`
- [x] T007 README, review, findings fixed

## Phase 1: Convergence (2026-12-24)

A re-check against the spec: 62 small breaks of the code (mutation testing) and an independent review that read the
driver against LiveKit Agents 1.9.6's source. Each task: the test first, seen failing (or catching the break it names),
then the code.

- [x] T008 [US2] A recogniser is waited for as long as the run waits (`final_response_timeout`, where LiveKit has it: not 1.9.1), so a slow one is not cut short at 10 s; the 3 s LiveKit allows between two final transcripts is written down as a limit per US2.3, constitution V (bug, in part)
- [x] T009 [US1] Drafting from audio other than WAV without PyAV says what to install, instead of an unexpected error per plan "Files and interfaces" (bug)
- [x] T010 [US1] An audio test's approval counts only if it says the person listened: the approval is not part of the hash, so one edited by hand ran as approved per US1.4 (bug)
- [x] T011 [US2] Pinned: the clip goes in whole 20 ms frames then half a second of silence; only final transcripts count; the stream and the recogniser are closed however the run ends; LiveKit's HTTP session is open; one try; a clip that is not WAV is found before the run per US2.1, US2.3, plan "Review focus" 2 (unpinned)
- [x] T012 [US1] Pinned: lengths and cuts follow the audio's own rate; half a stereo frame is dropped from both tracks; the call's own audio is cut from its track where it sits in the call; `--to-ms` is honoured; the driver is told where each test is per US1.1, US1.2, plan "Review focus" 1 (unpinned)
- [x] T013 [US1] Pinned: an audio draft needs a caller line and what the caller said (stripped); `--number 0` is a number per US1.1 (unpinned)
- [x] T014 README's version line and plan.md's files table say what the code does (doc)
