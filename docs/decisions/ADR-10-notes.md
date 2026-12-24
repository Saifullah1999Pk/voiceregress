# ADR-10: What the agent's code adds, and the model's own state

**Status**: accepted, 2026-12-23. Adds to ADR-01, ADR-07 and ADR-09.

## Decision

A message the agent's own code puts in the conversation during a call (a nudge after an empty turn, a note when the
caller goes quiet) is a `note`, with its role (developer or system), in the call record and in a test, in its place.
A replay sends it in that role, in its place, and the framework turns it into what its model takes, as it did on the
call: to Gemini, LiveKit sends a user turn wrapped in `<instructions>`, Pipecat a user turn (checked in LiveKit 1.9.1
and 1.9.6, Pipecat 1.17 and 1.19). `draft` treats a note like a tool's result: the step after it is the one judged, and
on a record that does not keep a reply's own steps in order (Pipecat) the step after a note still drafts, since the
code adds a note between two replies. The instructions before the first line are not a note.

A step also keeps the model's opaque state for it, when the provider gives one (`signature`: Gemini 3's thought
signature, base64), and a replay sends it back with that step. Where none was recorded, Google's placeholder is sent
(ADR-09).

Both are new and optional: schema version 1 stays, and an older release refuses a note by name (ADR-07) and a test
with a signature as an unknown field (ADR-09), so neither replays the wrong thing.

## Why

order-agent's code tells the model "You said nothing. Continue the call" after an empty turn; LiveKit keeps that only
in the agent's own conversation, not the session's history, and the failure after it never came back (Milestone 6).

Recording the note was not enough. With the call's words and the note, but without Gemini's thought signatures, the
clinic agent's failure came back 0 of 10 times; with the call's signatures, 10 of 10. The model carries part of its
reasoning from step to step in them, so the words alone are not the state the model was in. A fixed agent still gets
them for the steps the call took (they are part of the call, as its lines are) and is judged on its own next step.

There is no option to replay without them: a call's signatures are part of its state, as its lines are, and a
replay without them tests a moment that never happened. To compare, edit a copy of the test (its hash then differs).
Signatures are not redacted (a pattern would break them); they are opaque, encrypted by the provider, and no words of
the call are known to be readable from them. `argument_said` with `from_tools: true` also takes a number from a note:
the agent's code gave it, as a tool would.

LiveKit's Google plugin keeps signatures on the model, by tool call id, and has none for text; Pipecat keeps them in
the context with a bookmark (a tool call's id, or a reply's text). The recorders read them from there; both are not
public and may change with a release, which then shows as a replay that no longer repeats the call, not as a pass.
