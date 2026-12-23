# Research: Recording from LiveKit

## Review (2026-12-22, base 5a8fa7c, head 085358f, plus order-agent 63b5099)

An independent review read the recorder against LiveKit Agents 1.9.1's source. It confirmed: `RecorderIO`'s
methods, swapping `session.input.audio` after start (LiveKit restarts its audio forwarding), shutdown callbacks
running after the session closed (so the report is final), `function_tools_executed` firing also for cut-off tool
calls, and no write races (all writes happen on the event loop, with nothing awaited in between).

| Finding | Effect | Fixed by |
| --- | --- | --- |
| A session with no audio output: the wrapped output never reported the end of a reply | every reply would stall | record no audio then, as LiveKit does |
| Reading or putting back the audio streams was outside a `try` | could raise into the call | caught and written down |
| The audio's start time was written only at the end | a call that stopped mid-way lost its audio | written as soon as the audio starts |
| The call id came from the room name | inbound phone rooms carry the caller's number | such names become `call-<time>` |
| A damaged report refused the whole import; odd items raised | traceback instead of a record | fall back to `events.jsonl`; odd items left out and counted |
| The format was checked after the fields | a newer format gave a field error | format checked first |
| Lines said before the recorder started got time 0 | order lost | the call starts at its first item |
| `recording.json` rewritten in place, errors unbounded | a crash mid-write could leave it unreadable | written whole or not at all; 20 errors at most |
| order-agent ran `git` on the call's event loop | a pause of up to 5 s | run in a thread |

Left as they are: a reply already being spoken when `record()` starts keeps the old audio sink (the README says to
start recording before the agent speaks); console mode's text/audio toggle replaces the wrapper (development only).

The voiceregress environment has livekit-agents 1.9.6, order-agent 1.9.1; the files the recorder uses differ only
cosmetically between the two.

## T005: two live calls (2026-12-23)

No person on the line: order-agent's `voiceregress_calls.py` (commit 9e3b296) plays the restaurant in a browser call
on a local test agent (`order-agent-test`, so the server's agent is never involved). Kokoro speaks five lines, each
once the agent's `lk.agent.state` has gone from speaking back to listening; the recogniser is Deepgram through
LiveKit's gateway, as on the server. The recording is then read by `RecordingSource`, with no exporter of order-agent's.

| Call | Result |
| --- | --- |
| Clean (SC-001) | PASS: 12 events (5 caller and 5 agent turns, the agent's `end_call` and its result); replay: transcript yes, audio yes; no gaps |
| Recorder broken while the agent answered line 2 (SC-002) | PASS: the call went on to the agent's own `end_call`; `import` lists "recorder error: writing a conversation item: PermissionError"; the item that was lost came back from LiveKit's report |

The break: the conversation file is swapped for a folder of the same name, so the recorder's next write fails, and
put back when the agent's turn is over. The first try heard nothing: LiveKit's agent listens only to a track
published as a microphone, which the script now does.
