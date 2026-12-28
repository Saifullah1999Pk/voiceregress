# Research: Original-audio replay

## The 18 December call (20261218-154424), measured 2026-12-22

The caller's audio is order-agent's own copy (16 kHz mono, 113.7 s; the server's copy is the same size). Its time
matches the call's: the server's per-line log shows each final transcript at the same second as the call record.
On the call the recogniser was Deepgram Nova-3 through LiveKit's gateway (the server's log names it on every line), and
the server ran order-agent `e73dd31` (its git reflog: checked out 2026-12-17 14:34 UTC, replaced 2026-12-18 12:26 UTC;
the call was at 10:44 UTC). "At the call" below is that commit, in a frozen worktree, its recogniser built by its own
`gateway_stt` (hint words: the restaurant's dish names). "Now" is `feat/voiceregress` (`replay_target.build_stt`: the same
plus 25 common dish words, added 18 minutes after the call because of it).

| Clip (call time) | Said (local Whisper; confirmed by ear when Saif approved both tests, 2026-12-23) | Heard on the call | At the call | Now | Local Whisper |
| --- | --- | --- | --- | --- | --- |
| event 16, 55.7-61.3 s | the chicken **tikka** was for 600 rupees | the chicken **pickup** | 0/10 heard "tikka" | 0/10 | 10/10 |
| event 21, 68.0-72.6 s | so for chicken **karahi** only | for chicken **thigh** only | 0/10 heard "karahi" | 0/10 | 10/10 |

Every Deepgram run heard exactly what the call heard, word for word: the replay reproduces the call's mishearings.
The 25 common dish words did not fix either. order-agent's local Whisper (its other setting) hears both right.

## What did not reproduce

The planned clip, event 4 ("chicken karahi for 1450", heard on the call as "we have chicken. Could I For 14, 15?"),
is heard today as "chicken karahi for 14 and 15" by the call's own settings, every time (10/10), streamed fast or in
real time. Same code, same audio, same model name: the cause is outside what a replay controls (the live audio path, or
a change on Deepgram's side). As the plan says, another mishearing was chosen. The final review of spec 013 credited
the common dish words with this change; the measurement shows the call's own settings already hear "karahi".

## Tried on the Deepgram side (one run each, both clips)

| Setting | Event 16 | Event 21 |
| --- | --- | --- |
| `language: en-IN` | pickup | thigh |
| `language: multi` | pickup | "try" |

Not tried: other models or providers through the gateway (AssemblyAI, Speechmatics, Cartesia). Choosing a recogniser
is order-agent's decision, outside this milestone.

## Lessons

- LiveKit's free plan limits how many gateway recognisers are open at once: repeats started 1 s apart overlapped and got
  `429 MaxConcurrentGatewaySTT` (retried). `--interval 8` (longer than a clip's run) gave none.
- Pushing the clip as fast as possible and in real time gave the same words on every clip tried.
- Gateway audio used for this research: about 7 minutes of LiveKit's free credit.

## Review (2026-12-22, base 2e033a4, head 991793d, plus order-agent 51ec1dc)

An independent review confirmed: the clip's hash is in the test's hash and checked before every run; clip paths cannot
leave the test's folder; Ogg decoding keeps samples in place and channels apart (PyAV 19.1); the driver works with
LiveKit's own stream class on 1.9.1 and 1.9.6; release 2e033a4 refuses an audio test by naming `heard`.

| Finding | Fixed by |
| --- | --- |
| LiveKit's gateway stream ends quietly when the recogniser never answers: that was "heard nothing", a failure | no final transcript at all is an error; a final with no words is still "heard nothing" |
| A broken agent target stopped the audio tests (not the other way round) | each mode's target errors only its own tests |
| A WAV cut off mid-write raised a plain ValueError | read to its last whole sample |
| A bad `--heard` pattern gave a traceback | explained |
| `draft-audio` ignored the call's audio hash | refuses audio changed since the import |
| "fourteen, fifty" counted as 1450 for `heard_number` | a comma outside a number ends one |
| Two test files with one id shared a clip folder | refused |
| The driver retried inside LiveKit as well as in `run` | `max_retry=0`, as in transcript replay |
| A wide clip can hold another caller line, which `verify` cannot see | `draft-audio` warns |
| The JSON Schema does not say the mode rules | said in the field descriptions |
| `*.ogg` not git-ignored | ignored |
| order-agent's `build_stt` copied session_factory's branch | one shared function (order-agent) |

Left as they are: `blockers` builds the recogniser once to check its type and does not close it (both recognisers used
here open nothing until they run).

## Re-check (2026-12-24, base 53cde6e)

Spec Kit's converge step, by hand: 62 small breaks of clips, hearing checks, drafting, approval, the driver and
`draft-audio` (46 caught), and an independent review against LiveKit Agents 1.9.6's source.

| Found | Effect | Now (task) |
| --- | --- | --- |
| LiveKit 1.9.6 ends a stream's best-effort drain normally after `final_response_timeout`, 10 s by default, and the gateway's drain is best effort | a recogniser slower than that gave part of its words: a failed test that should have been "could not run" | waited for as long as the run (T008); but see the 3 s limit below |
| The fix above, as first written, passed `final_response_timeout` always | order-agent's LiveKit 1.9.1 has no such option: every audio run would have been refused | passed only when LiveKit has it (T008) |
| PyAV is imported inside the decoder, not when its module loads | `draft-audio --audio x.ogg` without it: "unexpected error", not what to install | the command line names the extra (T009) |
| `is_approved` checked the hash only, and the approval is not part of it | an audio approval with `listened` taken out ran as approved | it must say the person listened (T010) |

The other 15 breaks not caught were behaviour without a test (T011-T013). Three got through only because every test
used 16 kHz audio and lengths that divide evenly. One is equivalent: a transcript test never has a clip, so the
driver's mode check is not needed beside its clip check.

Afterwards: the 16 again and 6 of the fixes' own: all caught but that one.

Left as they are:
- **The 3 s between finals.** A second review found that LiveKit's gateway client (1.9.1 and 1.9.6, `inference/stt.py`,
  `FINAL_TRANSCRIPT_INACTIVITY_TIMEOUT = 3.0`, no option) ends the stream normally 3 s after a final transcript if no
  other comes. The clip goes in faster than real time, so its finals arrive after the input ends: a recogniser that
  pauses more than 3 s between two of them gives part of the line, judged as a failed test. It reproduced with a fake
  gateway (final, 5 s, final). It did not show on the 18 December clips, which gave the same words in every run.
  The likely remedy is to play the clip in real time, so the finals come while it plays, as on a call; it changes how
  SC-001 was measured, so it needs live runs to confirm, and is left for a later change. Overriding LiveKit's private
  constant was not done: a gateway that never closes would then turn every run into "no answer".
- A recogniser that sends no final transcript at all for a clip with no speech gives "could not run", not "heard
  nothing". LiveKit's gateway ends a stream the same quiet way when the recogniser never answers, so the two cannot be
  told apart. The spec's edge case "the recogniser hears nothing at all" holds when it answers with no words.
- If the gateway refuses while the clip is still going in, the error says the stream is closed, not why. It is still
  "could not run". *Since Milestone 11 the driver listens while the clip plays, so the recogniser's own error comes
  first, and "the 3 s between finals" above is closed: the clip plays in real time
  ([research](../011-real-time-audio/research.md)).*
