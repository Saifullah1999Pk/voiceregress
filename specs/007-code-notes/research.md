# Research: Messages the agent's own code adds

## The proof, first attempt: the note alone is not enough

The clinic's code adds a note when the caller goes quiet (`call.py quiet`).

- Today's clinic agent (Milestone 5's numbered-steps prompt) answered both note wordings correctly in a live call
  ("Help them finish their booking.", "Move the booking along so the call can end."): it asked which time again.
- The clinic agent before its fix (da99b30, scratch copy) booked 10:00 right after the note (call-20261223-103935).
  `check` found it (argument_said, event 6); `draft` kept the note last in `already_done`; `verify` passed.
- Replayed 10 times on that same unfixed agent: **10 of 10 passed**. The failure did not come back.

## Why: Gemini's thought signatures (H1, confirmed)

After each Gemini 3 response Pipecat keeps a thought signature in the context (`LLMSpecificMessage`, google), sent back
with the next request: opaque state of the model's own reasoning. The recorder left them out (they are not words), and
the replay sends Google's placeholder instead. A live context saved just before the note (scratch `m7/probe_a.py`),
plus the note, replayed on the unfixed agent (`m7/probe_b.py`), gemini-3.5-flash-lite:

| Replay | Booked a time the caller never chose |
| --- | --- |
| with the call's real thought signatures | 10 of 10 |
| without them (what voiceregress sent) | 0 of 10 (1 of them a 503 error) |

So for Gemini 3 the words of a call are not the whole state the model was in; a replay without the signatures puts it
in a different state. This is the likely reason Milestone 6's two real failures never came back either (LiveKit's
Google plugin keeps signatures too, by tool call id). Next: record the signatures and send them back.
