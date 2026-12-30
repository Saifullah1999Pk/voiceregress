# Research: Replay a barge-in

Measured 2026-12-30 on order-agent's LiveKit agent (Deepgram `nova-3` through LiveKit's gateway, Silero voice
detection, its turn handling: VAD turns, VAD interruptions, false interruptions resumed), on this machine.

## The loss, and where it is

Milestone 25's scripted calls lost the caller's first words whenever they spoke over the agent, in 6 of 6 calls. The
same audio, played into the same recogniser alone, was heard. A spike played the call's recorded caller track into a
LiveKit `AgentSession` with no room, at the speed of speech, through order-agent's recogniser, voice detection and
turn handling: with the agent "speaking" silence when it spoke on the call, the session heard "Con, how can I help
you?"; with the agent silent, "Hello, Bandu Khan. How can I help you?". The words are lost in the session while the
agent speaks, and a replay with no room and no person reproduces it.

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

23 mutations of the new code: 22 caught by a test. The one left (the listener answering its turns) is a second guard:
its empty `llm_node` already keeps every reply from the model and from speaking.
