# Research: Speaking times on Pipecat

Measured 2026-12-30 with Pipecat 1.19, offline: a pipeline of Pipecat's own user and assistant aggregators (voice
detection starts a turn, a speech timeout ends it), a real TTS service and a real output transport, with the model
and the voice faked; the recorder as the pipeline's observer.

## How Pipecat orders it

- The output transport pushes `BotStartedSpeakingFrame` and `BotStoppedSpeakingFrame`; a broadcast frame comes twice,
  one each way.
- The user aggregator writes the caller's message (and passes the context to the model) **before** it broadcasts
  `UserStoppedSpeakingFrame`. So a message written with the turn's times has no end yet.
- `VADUserStartedSpeakingFrame` and `VADUserStoppedSpeakingFrame` carry the wall-clock time of the decision and how
  long the voice detection waited (`start_secs`, `stop_secs`): the speech began at `timestamp - start_secs` and ended
  at `timestamp - stop_secs`, before the message is written.
- A reply the caller cuts before its first sentence reached the assistant aggregator leaves no message; a caller turn
  of noise (voice detection, no words) leaves none either, once Pipecat's timeout ends it.

## Design

The caller's times come from its voice detection when the pipeline has it (the real speech), else from its turns
(the message is then held until the turn's stop, which follows at once). The agent's come from its output. Speech no
message took is dropped when the next turn of that speaker begins: the caller's from before its last turn ended, the
agent's (and the cuts in it) from before the caller's last turn began. A start while one is open, or a stop with none
open, is the second copy of a broadcast. A message is marked cut off when an interruption frame fell inside its
speech (any interruption source counts: a key press too).

## Review

1 critical, 2 important, 6 minor, found against Pipecat's own source and a real pipeline; fixed test-first:
- **Critical:** the caller's message is written before its turn's stop, so no caller turn had an end and no reply was
  measured. Now from voice detection, or the write held for the stop.
- **Important:** speech of a turn with no message went to that speaker's next one (a cut reply's start and cut to the
  next reply; a cough's start to the next line). Now dropped at the next turn.
- **Important:** the README and the specs row claimed what only the fake-clock tests showed; the real-pipeline test
  sent frames in an order Pipecat never uses. Replaced by tests on the real pipeline: both speakers' times and two
  replies measured (about 0.3 s); a barge-in's next reply after its caller line and not cut off; a cough 7 s before
  the first line not taken as its start.
- Minor, fixed: broadcast copies; a failure giving times no longer loses the messages; the `--over-agent` message.
  Kept: the caller's times from its turns end a little after the speech (the README says so); any interruption source
  counts as the caller cutting in.

## Re-review of the fixes

0 critical, 2 important, 3 minor; fixed test-first (the reviewer's pipeline in each mode, then fake-clock tests):
- **Speech that opened no turn** (a backchannel under a strategy that waits for words, speech while muted) became the
  next line's start (2.4 s instead of 7.6 s). At a turn's start only speech still going on, or that ended in the last
  2 s, is kept.
- **A turn that ends before its speech does** (a recogniser that decides turns while voice detection still hears the
  caller): the line had no end. The write now waits for the speech's end, and falls back to the turn's.
- Minor: speech resumed just before the last turn's stop kept for the next turn; a barge-in draft from a Pipecat call
  refused (it could not run); agent speech never put in the context (Pipecat Flows' `append_to_context=False`) is
  counted as part of the next reply, as the README says.

Barge-in replay into a Pipecat pipeline is not built: a barge-in test cannot be drafted from a Pipecat call.
