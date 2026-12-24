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

## Re-check (2026-12-24, base 8b7b001)

Spec Kit's converge step, by hand: the spec, its edge cases and the plan's review focus against the code; 76 small
breaks of the recorder, the folder reader, replay modes and `import` (mutation testing); an independent review that
read the recorder against LiveKit Agents 1.9.6's source. 49 breaks were caught, 27 were not. The review found what
the breaks could not:

| Found | Effect | Now (task) |
| --- | --- | --- |
| The history's first write and both handlers shared one `try` | one item that could not be written left the whole call unrecorded | each step and each item on its own (T007) |
| LiveKit 1.9 puts some items in the history with no event: a tool's late result (`<id>_final`, after an interruption releases a tool still running, or `ctx.update()`) and `agent_config_update` | written only in the report: a call that stopped early kept the placeholder "still in progress" as the result | written at the next event, when a tool ends and at the end (T008) |
| Agent inputs that are not plain JSON (a time, a path) | `record()` gave up: no recording | written as their text (T009) |
| Unreadable lines of `events.jsonl`, a tool result with no call, a change of instructions or tools during the call, audio started but missing or empty | left out in silence | each listed in `gaps` (T010) |
| The LiveKit recorder kept its own copies of whole-file writing, folder names and the error cap, and its docstring promised errors "once per kind" | two copies to keep alike; a promise the code did not keep | it uses the shared folder writer (T015) |

Every call starts with one `agent_config_update` (the agent's first instructions; seen in all four saved LiveKit
reports), so only one after the first line is a gap. order-agent never changes its instructions or tools mid-call.

The 27 breaks not caught: 3 change nothing anyone can see (offsets are never negative, since the call starts at its
earliest item; LiveKit has no message roles besides the four; LiveKit sets the audio's start when recording starts,
so writing it again at the end changes nothing). The others were behaviour without a test, now pinned (T011-T014).
One was a test too weak to see a change: `pytest.approx` without `abs=` is relative, about half an hour on a Unix time.

Pinning found one more fault: catching up on the history after an event's own items put a late line after the tool
batch that followed it when a coarse clock gave both the same time; it now catches up first.

Afterwards, 101 breaks in all (the 49 original ones whose code had not changed, 52 of the new and moved code): all
caught but four that change nothing a user sees (the three above, and writing `recording.json` a second time after it
is replaced, which differs only if the process dies between the two writes).

Left as they are: audio that holds no caller frame at all (RecorderIO writes the file at start) is still referenced:
telling silence from speech needs the audio decoded, and an audio test's own run reports what it heard. SC-003 is
shown with the 18 December call's record, which has no caller audio, as the 17 December one did.

A second review read the re-check's changes against LiveKit 1.9.6 (and order-agent's 1.9.1) and broke the new code in
16 places of its own; all were caught. It confirmed the catch-up costs well under a millisecond per event in a long
call, that a later write of an item is never the less complete one (so the last one counts), and that Pipecat's
folders are unaffected. What it found, now done:

| Found | Now |
| --- | --- |
| LiveKit adds a handoff, then the new agent's instructions, at every change of agent (a handoff, an agent task starting or ending): the gap for a change of instructions would have fired on every such call | a change right after a handoff is a new agent starting, not a gap |
| A realtime model's turn that is interrupted puts only a tool's output in LiveKit's history | its call is taken from `events.jsonl`; a call with no output there stays out, as the model never saw it |
| Agent inputs written as text were not said to be | listed in `gaps`: a replay may need the real ones |
| A JSON line that is not an item was skipped uncounted; an item with no id could take the place of one whose id is a number | counted; keyed by its line |
| Two lines of the recorder were outside its `try` | inside |
