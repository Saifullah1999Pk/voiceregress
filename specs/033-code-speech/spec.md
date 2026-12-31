# Feature Specification: Speech of the agent's code outside the model's context

**Feature Branch**: `033-code-speech`
**Created**: 2026-12-31
**Status**: Draft (Milestone 33)
**Input**: The README's "not yet" list: on Pipecat, agent speech that never enters the model's context (a filler or a
greeting said with `TTSSpeakFrame(..., append_to_context=False)`) is counted as part of the next reply: the recorder
gives every agent message the speech since the one before. The reply then seems to start early (wrong reply times in
`show` and `check`), and the filler's speech is not anywhere of its own.

## Requirements

- **FR-001** (as amended by the review): the Pipecat recorder follows what the output transport plays (its own push
  of each TTS context's `TTSStartedFrame`, which says whether the words go in the context, and of their
  `TTSTextFrame`s); a stretch of speech played while such a context plays is the code's. It is written as a `code_speech` item (its text, when it
  began and ended), and no message is given it.
- **FR-002**: The importer puts these on the call (`code_speech`: text, `spoke_from_ms`, `spoke_to_ms`, optional,
  schema version 1), not among its events: the model never saw them, so a replay never gives them to it. A span off
  the call's clock is left out with a note.
- **FR-003**: `draft-audio --over-agent` counts the code's speech as the agent speaking (a mute while the agent speaks
  followed it on the call), also as its first speech.
- **FR-004**: README, schema. A stretch of speech that held both the code's words and the reply's (no pause between)
  stays the reply's: the README says so.

## Success Criteria

- **SC-001**: On a real Pipecat pipeline with a filler said outside the context before a tool's reply, the reply's
  times start after the filler's, and the filler's are on the call.

## Review

0 + 2 critical, 3 important, 6 minor. The first design gave a filler the next stretch to begin after it was queued:
a filler queued behind the model's words took their speech (C1), and one never played took the next reply's (C2);
fillers sent straight to the TTS service were never seen (I1). Redesigned on what the output transport plays: each
TTS context's `TTSStartedFrame` and its words as the transport passes them on (the recorder now sees every push, and
reads all else at its first). Proven on a real pipeline (real TTS base and output transport, the audio played at
the speed of speech, a processor between them) on Pipecat 1.19 and 1.17: the model's words then a filler, a filler
the TTS never voiced, two fillers, a line after the reply, a greeting queued on the task and one sent to the TTS
service. The README names the real limit (a TTS without contexts, a transport not Pipecat's). Accepted: the importer's
clock check rarely applies (the recorder writes the item when the speech began).

Re-review of the redesign: 0 critical, 2 important. Fixed: the code's context stayed "playing" after it ended, so a
sound the code played next and the reply became one wordless code stretch (the reply lost its times); it now ends
with the transport's `TTSStoppedFrame` and with an interruption, speech that goes on past it is the agent's, and a
reply's context starting within a code stretch splits it. A filler the caller cut into kept no words (a TTS without
word times passes them at the audio's end): it keeps the words the TTS made, marked `interrupted`. Proven on real
pipelines on 1.19 and 1.17 (a chime after a filler, a cut filler), and the TTS cases Pipecat's own never give (no end
of a context, no end after a cut) by direct tests.

Final check: 0 critical, 0 important, 3 minor, in speech-stream pipelines (an avatar between the TTS and the
transport), where the transport stops the agent only after a silence. Fixed: speech after the code's words ended is
the agent's only if the transport still said it spoke past them, so the wait after a filler is no reply's start, and
the filler ends where its context did.
