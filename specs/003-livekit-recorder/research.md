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

## Still to do (T005)

A live order-agent call recorded and imported (SC-001), and a forced recorder error during a live call (SC-002).
Saif will make the calls later.
