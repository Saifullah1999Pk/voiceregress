# Research: Show interruptions and timing

Measured 2026-12-30 on order-agent's LiveKit agent (Gemini `gemini-3.5-flash-lite`, Deepgram `nova-3` through
LiveKit's gateway, Kokoro speech) on this machine, under a test agent name. No person: a script plays the
restaurant with Kokoro and starts some lines 1.5 s after the agent begins speaking, so they cut into it.

## What a record lost

The first call's record kept only `interrupted` on two agent turns. LiveKit's session report has, per message,
`metrics.started_speaking_at` and `stopped_speaking_at` (and for the agent `e2e_latency`): enough to show when each
turn was spoken, how long each reply took, and how far into a cut-off turn the caller began. A transcript replay is
already faithful to a cut-off turn: LiveKit gives the model only the words spoken before the cut (its provider
format ignores the `interrupted` flag).

## The scripted call, shown (SC-001)

```text
   3  22.2-28.0 s  agent: What do you have that is spicy, and what are the prices?  [replied 2.5 s after the caller
                   stopped; cut off: the caller began 2.2 s in]
   5  32.4-37.7 s  agent: My delivery address is ...  [replied 4.9 s after the caller stopped; cut off: the caller
                   began 2.1 s in]
  timing: 2 replies measured, slowest 4.9 s (event 5); the agent was cut off at events 3, 5
```

The restaurant then confirmed a total for an order the agent never got to place, and the agent ended the call as
not ordered.

## Words lost in a barge-in

In all 6 calls the caller's first words over the agent's opening ("Hello, Bundu Khan, how can I help you?") were
lost: the record begins "Khan, how...", "Dukhan, how...", "Con. How...", "Yukon, how...", "Con, how...",
"Tikkaan, how...". The same caller audio, cut from one call's recording and played into the same Deepgram recogniser
alone (an audio replay, no agent speaking), was heard "Hello, Bundukan. How can I help you?". The words are in the
audio and the recogniser hears them: the live call loses about a second of speech at a barge-in. **Corrected by Milestone 26:**
the loss is LiveKit's echo-cancellation warm-up, which drops the caller's audio during the agent's first seconds of
speech in a session; every loss here was over the agent's opening, and later barge-ins were heard in full An audio test
cannot catch this yet, as it replays the clip without the agent speaking; it is left for a later milestone.

## A crash in LiveKit's resampler (SC-003)

The first try aborted the agent's process with a modal dialog: "Assertion failed! livekit_ffi.dll ...
soxr-sys/src/fft4g_cache.h line 13, LSX_FFT_BR == NULL". In soxr-sys 0.1.3 the FFT cache is set up on first use
behind an unsynchronized check (`FFT_LEN >= 0`), its lock is compiled out (no OpenMP), and it is never cleared; it
grows the same way. Two threads setting up their first resampler at once, as a call starts its audio streams, abort
the process. `warm_up()` runs one conversion per common pair of rates before any call. With it at the agent's start,
5 more scripted calls ran with no crash (the crash came once in one call without it; 5 calls are evidence, not
proof). Slowest replies in those calls: 2.9 to 8.3 s.

## Other

- The project's address pattern (`House 12\b[^.?!]*?(Islamabad|F-7/2)`) did not match the cut-off line "My
  delivery address is House 12, Street 4,": the cut came before the city. A pattern that needs the end of an address
  misses a cut-off one; the README's advice to write patterns that match a part holds.
- Not measured: Pipecat records (they carry no speaking times yet).

## Independent review

0 critical, 0 important, 10 minor, all fixed test-first. The reviewer imported all 8 recordings on disk with main's
and this branch's importer: without times, every offset, start, end and audio start is the same. In a fresh process
with 16 threads making their first resampler at once, 2 of 30 runs hit the resampler's assert without `warm_up` and
0 of 40 with it. Fixed:
- A speaking time on another clock (more than 10 min before the call's first item or 1 h after its last) is left out
  and listed in the gaps, instead of moving the start of the call to 1970.
- A start without an end is kept: a realtime model gives the caller's message only a start.
- Only the caller's and the agent's messages carry times; the call's end covers the last speech.
- `warm_up` warms every resampler quality (speech recognisers use HIGH, voice detection QUICK) and takes LiveKit's
  `prewarm_fnc` argument; the README says `record`'s own warm-up can come too late.
- `show` keeps its columns in line and each event on one line; `check` says when no reply could be measured, reads
  times under 0.1 s with two decimals, and words a slowest reply that began early.
- Importing a recording again over a call stored by 0.15.0 no longer reports different content because of fields an
  older release left empty; a real difference says how to replace the stored call.
- Tests pin equal start and end times, and `show` with only a start.

Scoped re-review of the fixes: 0 critical, 0 important, 2 minor, fixed: the README told users to pass `warm_up` as
`prewarm_fnc`, which would replace a prewarm that loads models (now: call it from yours, or `setup_fnc`); a start
without an end now shows as "from 1.5 s". Long tool results stay in full, on one line.
