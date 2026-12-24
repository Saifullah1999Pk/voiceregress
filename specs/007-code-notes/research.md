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

## The proof, with the signatures (SC-002: met)

Recorded with the clinic before its fix (da99b30 in a scratch copy; `agent_version` is empty for that reason) and the
quiet script: the agent asked which time, the clinic's code added "The caller has gone quiet. Move the booking along
so the call can end.", and the agent booked 10:00 (call-20261223-105312, committed in `examples/clinic`). `check`
found it (argument_said, event 6); the draft holds the note last in `already_done` and two signatures; `verify` passed.
Approved in a scratch copy only, as a measurement. 10 replays each, `--interval 4.5`, gemini-3.5-flash-lite:

| Clinic agent | Passed | Booked a time the caller never chose |
| --- | --- | --- |
| before its fix (da99b30) | 0 of 10 | 10 of 10 |
| fixed (today's numbered-steps prompt) | 10 of 10 | 0 of 10 |

The fixed agent gets the unfixed agent's signatures for the earlier steps (they are part of the call) and still holds.
Live, today's clinic answered both note wordings correctly; the first wording made no failure even unfixed, so the note
was made more pushing, as a silence handler that wants calls to end would be.

A Pipecat record does not keep a reply's own steps in order, so `draft` refused later steps there (Milestone 6); a note
is added between two replies, so the step after one drafts (this call needed it).

## Independent review

3 important, 9 minor, confirmed with offline probes (scratchpad `review007/probes`). Fixed test-first:

| Finding | Fix |
| --- | --- |
| Redaction ran over signatures (a `\d{5,}` pattern broke 1.6-10% of real-size ones; the replay then dropped them) | `signature` and a note's `role` are never redacted |
| LiveKit re-makes its instruction items (`lk.*` ids) with a new time on every update: recorded as notes | `lk.*` items are skipped |
| `current_agent` raises while no agent runs: the recorder could raise into the call | read it inside a guard; no agent is nothing to read |
| A text signature could attach to an earlier line with the same start | text signatures attach to the first matching reply after them |
| Signatures were not checked as base64 | the schema refuses one by name |
| The LiveKit driver did not look inside wrapped models | it finds the plugin's stores as the recorder does |
| Pipecat logged signatures as incompatible on other models | sent only to a Gemini adapter |
| The wrapped-model walk had no visited set | it has |
| Docs: signatures not redacted; `from_tools` counts notes | ADR-10, README |

Declined, with the reason in ADR-10: an option to replay without signatures (they are part of the call's state).
While fixing, a test flaked in 1 of ~6 full runs: the recorder excluded the instructions by time, and Windows' coarse
clock gave them the start's time. It now excludes what the agent's conversation held at the start by id (8 of 8 runs).

## The same proof on LiveKit (T006)

`examples/clinic/clinic_livekit.py` is the clinic on LiveKit Agents with the same prompt, tools and model;
`call_livekit.py` runs the scripts in a LiveKit text session (no room) with the LiveKit recorder; the clinic's code adds
its note with `update_chat_ctx`, as order-agent does. Live: the recorder found the note in the agent's own
conversation and the tool call's signature in the Google plugin's store (it keeps none for text); the import had no
gaps. With the clinic before its fix, 1 of 3 calls that first asked for a time then booked after the note
(clinic-livekit-20261223-131532, committed). 10 replays each, `--interval 4.5`, gemini-3.5-flash-lite, LiveKit 1.9.1:

| Clinic agent | Passed |
| --- | --- |
| before its fix, with the call's signature | 2 of 10 |
| before its fix, the signature removed (scratch copy) | 10 of 10 |
| fixed | 10 of 10 |

So LiveKit depends on the signatures as Pipecat does, and the path works on both frameworks.

## Re-check (2026-12-24, base 0f32442)

The recorders, the folder reader and drafting around notes were re-checked with Milestones 3, 5 and 6. This re-check
took the rest: 34 small breaks of signatures, notes in the replays, redaction and `check` (19 caught), and an
independent review that ran LiveKit's and Pipecat's own Gemini conversions offline.

| Found | Effect | Now (task) |
| --- | --- | --- |
| The Pipecat replay merged a batch of tool calls into one assistant message; Pipecat's Gemini adapter signs only a model message's last part | the first call's recorded signature was lost and Google's placeholder sent on both: Gemini in another state than on the call | one message per call, each followed by its result, as Pipecat's own context holds a batch (T007) |
| The LiveKit replay gave the placeholder to every call of `already_done` with none recorded | the other calls of a signed batch were signed, where Gemini on the call left them unsigned (whether Gemini minds is not known) | only a batch with no recorded signature, on its first call (T008) |

Checked and as on the call: a note mid-call reaches Gemini in its place as a user turn (LiveKit wraps it in
`<instructions>`); signatures go only to Gemini; redaction leaves signatures and roles alone and redacts a note's text.

Afterwards: the 15 breaks not caught at first were behaviour without a test (T009, T010); with 9 of the fixes' own,
all 24 are caught (two first needed a test that could see them: a signature before a caller's line, and the same
call in two different stores).
