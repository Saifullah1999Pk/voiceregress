# Implementation Plan: Messages the agent's own code adds

**Architecture:** a new kind of event in the call record and of step in the test, `note` (`role`: developer or system,
`text`), in place in the conversation. The folder reader turns a developer or system message that comes after the
conversation started into a note (the instructions before it stay out); the LiveKit recorder also writes the messages
it finds in the agent's own conversation that never reached the session's history. `draft` treats a note like a tool's
result: the step after it is a later step, so `already_done` may end with a note, and `recorded_response` starts after
it. Both drivers send a note in its role. **Spec:** `specs/007-code-notes/spec.md`. **Constitution check:** passes.
Schema stays v1: a new kind is refused by name by older releases (ADR-07); core stays framework-free.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/calls.py` | `NoteEvent(CallEvent)`: `type: "note"`, `role: Literal["developer", "system"]`, `text` |
| `schema/cases.py` | `Note(Model)`: the same fields; in `Step`; `already_done` ends with a tool result or a note |
| `adapters/folder.py` | developer/system messages after the first turn become `note` events; the gap goes |
| `adapters/livekit/recorder.py` | on each item and tool round, writes new developer/system messages of `session.current_agent.chat_ctx` that are not in the session's history |
| `regression/draft.py` | `_step_start`: after the last tool result or note; `_step`: `NoteEvent` to `Note` |
| `store/redact.py` | a note's text is redacted like a line |
| `cli/main.py` | `check` shows a note as `note (developer): ...` |
| `adapters/livekit/transcript.py`, `adapters/pipecat/transcript.py` | a note is a message in its role |
| `examples/clinic/` | the caller goes quiet; the clinic's code adds a note; the failure in the step answering it |
| `docs/decisions/ADR-10-notes.md`, README | the decision; the limit line goes |

## Review focus

1. Every existing test and record reads and hashes as before; an older release refuses a note by name.
2. The LiveKit recorder writes each note once, in its place, and never the instructions; a failing read of the
   agent's context does not reach the call.
3. A note between the caller's lines and the agent's reply, two notes in a row, a note after a tool result.
4. Gemini (both frameworks) given a developer or system message mid-conversation: what each framework sends.
5. A note's text with a phone number or address is redacted.
