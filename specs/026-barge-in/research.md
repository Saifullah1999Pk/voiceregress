# Research: Replay a barge-in

Measured 2026-12-30 on order-agent's LiveKit agent (Deepgram `nova-3` through LiveKit's gateway, Silero voice
detection, its turn handling: VAD turns, VAD interruptions, false interruptions resumed), on this machine.

## The loss, and where it is

Milestone 25's scripted calls lost the caller's first words whenever they spoke over the agent, in 6 of 6 calls. The
same audio, played into the same recogniser alone, was heard. A spike played the call's recorded caller track into a
LiveKit `AgentSession` with no room, at the speed of speech, through order-agent's recogniser, voice detection and
turn handling: with the agent "speaking" silence when it spoke on the call, the session heard "Con, how can I help
you?"; with the agent silent, "Hello, Bandu Khan. How can I help you?". A replay with no room and no person
reproduces it. The review found why: LiveKit drops the caller's audio during the agent's first seconds of speech in a
session, its echo-cancellation warm-up (`aec_warmup_duration`, 3 s by default; in 1.9.1 and 1.9.6), and during
uninterruptible speech. Every loss in the scripted calls was over the agent's opening, the call's first speech; the
later barge-ins (over the agent's third and fifth turns) were heard in full.

## Design

- **A mode of its own** (`barge_in`, ADR-12): its clip runs through the agent's whole listening path, not the
  recogniser alone, so it needs the project's session (`session:`), and its result is not an audio test's.
- **The agent's speech as silence of the recorded length.** The session reacts to the agent speaking (its output
  playing), not to its words; the spike lost the words this way.
- **An agent that never answers.** `on_user_turn_completed` stops each reply, and its `llm_node` is empty: LiveKit's
  preemptive generation asked the model once in a test before it was.
- **What was heard** is the session's final transcripts, in order. After the clip, the run waits for the caller's
  turn to end and for interim words to become final, up to `timeout`.
- **Drafting from speaking times** (Milestone 25): the clip runs from 300 ms before the agent's turns that overlap the
  line (or the line) to 500 ms after the line; a line the agent did not overlap is refused (an audio test is enough).

## Measured (SC-001, SC-002)

The test drafted from the scripted call's first caller line (`--heard bundu`), 3 runs each, 8 s apart:

| Replay | Heard | Result |
| --- | --- | --- |
| The agent speaking at its recorded times | "Con, how can I help you? Yes. We have that. What else would you like?" | fails, 3 of 3 |
| The agent's speech removed | "Hello, Bundukan. How can I help you? Yes. We have that. What else would you like?" | passes, 3 of 3 |

`verify` on the call: fails ("Khan, how can I help you?..."). The test detects the session's loss, not the
recogniser's. order-agent has no session function of its own; the measurement used one written beside the test
(its recogniser, Silero, its turn handling).

Not measured: Pipecat (the mode could not run there), a session with a turn-detector model.


## Independent review

1 critical, 5 important, 13 minor; fixed test-first:
- **Critical: every replay started a fresh session, so the warm-up dropped the caller's words over any agent turn**,
  while on the call it covers only the first. A test now records `agent_first_spoke_before_ms` (drafted from the record), and
  the replay then has the agent speak silence for the warm-up first. Live on order-agent's session, 2 runs each:

| Test | Replayed as | Heard | Result |
| --- | --- | --- | --- |
| line 2, over the agent's opening | drafted (first agent speech) | "Con, how can I help you?..." | fails, as on the call |
| line 2 | told the warm-up was over | "Hello, Bandukhan. How can I help you?..." | words kept (the pattern `bundu` did not match this spelling) |
| line 4, over the agent's third turn | drafted (the agent spoke before) | "Okay. What is the delivery address and your phone number?" | passes, as on the call |
| line 4 | a fresh warm-up (before the fix) | "The delivery address and your phone number." | first words wrongly lost |

- Important: the silent output can pause (LiveKit resumes the agent after a false interruption only with one that
  can); a run waits for the caller's turn to be committed, so a recogniser with no interim words is waited for and
  speech with no final transcript could not run; the listening agent has no model, voice or tools, so a session's
  realtime model is never opened; tests now cover the session cutting the agent, pausing, the warm-up, late finals.
  Which interruption mode LiveKit picks can depend on `LIVEKIT_DEV_MODE` and `LIVEKIT_REMOTE_EOT_URL`.
- Minor: spans in order and apart; agent turns of no length left out; the window's spans include the agent's speech
  in the lead and tail; an already-started session is refused; errors name the recogniser or the session; the
  session closes inside the HTTP context; `--over-agent --then` is refused before any rule runs; a window outside the
  audio says so; "a barge_in test". Kept: `blockers` builds a session it does not start (it holds nothing to close);
  settings on the project's own Agent (not its session) are not replayed, as the README says.

Mutations after the fixes: 19 of the new code, all caught by a test. Six first survived (the silent output's cut
ignored or not reported, no settling after the clip, the listener inheriting the session's model, a span played
from the clip's start, an empty interim taken for words still to come); a test now pins each. The span's test needed
a longer clip: the caller's committed turn cuts the agent, which hid how long it spoke.

## Re-review of the fixes

0 critical, 1 important, 6 minor; fixed test-first:
- **Important: a run waited for a committed turn**, but LiveKit commits none when every word was dropped (the warm-up,
  uninterruptible speech), nor with `interruption.min_words` above the words heard: the mode's main case could only
  time out as could-not-run. A run now ends once the caller has stopped and nothing more is heard (a final that comes
  late is waited for 3 s after the caller stopped), and judges what was heard; only interim words never made final
  could not run. A recogniser that sends no final at all is then heard as nothing (a failure): a session cannot tell
  it from words dropped, and an audio test of the clip can.
- A yes/no on the agent having spoken before became a time (see the next review: a clock, not speech counted).
- An interrupted warm-up replay could not run; recorded agent turns that overlap become one span; the listener takes
  no MCP servers; tests pin a partial warm-up, errors from another source, and the cases above (a fake voice
  detection, as with Silero).

Measured again live after these fixes, the tests drafted anew (`--heard "b[ua]ndu"` for line 2, `okay` for line 4),
2 runs each:

| Test | Replayed as | Heard | Result |
| --- | --- | --- | --- |
| line 2, over the agent's opening | drafted (no earlier speech) | "Con, how can I help you?..." | fails, as on the call |
| line 2 | told the warm-up was over | "Hello, Bandukhan." / "Hello, Bandu Khan." | passes |
| line 4, over the agent's third turn | drafted (the agent first spoke 9.3 s before) | "Okay. What is the delivery address..." | passes, as on the call |
| line 4 | a fresh warm-up | "The delivery address and your phone number." | fails ("okay" lost) |

## Third review of the fixes

0 critical, 1 important, 3 minor; fixed test-first:
- **Important: the warm-up is a clock, not speech counted.** LiveKit starts a one-shot timer at the agent's first
  speech and nothing pauses it (1.9.1 and 1.9.6); counting speech left a short greeting long ago with warm-up the
  call no longer had. A test now records how long before the clip the agent first spoke
  (`agent_first_spoke_before_ms`); the replay has the agent speak a moment to start the clock, and begins the clip as
  long after (or once the warm-up is over). A test pins it: 1 s before leaves 1 s of a 2 s warm-up, which drops the
  caller's tone; 2.5 s before leaves none.
- A final for one stretch of the caller's speech no longer ends the wait for another's: the run counts stretches that
  ended against finals heard.
- A session with neither voice detection nor `turn_detection="stt"` cannot tell when the caller speaks: the README
  says to give it one.
