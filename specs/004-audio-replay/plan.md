# Implementation Plan: Original-audio replay

**Architecture:** an audio test is a test case in mode `audio`: a clip of the caller's audio cut from the call, what
the caller really said, and checks on what is heard. The core cuts clips, judges what was heard and reports each mode
apart; it imports no framework. Playing a clip into a recogniser is a driver in the LiveKit adapter. The project names
a function that builds its recogniser, as it names one that builds its agent.
**Spec:** `specs/004-audio-replay/spec.md`. **Constitution check:** passes. II: the driver is in the adapter. III: the
checks are deterministic. IV: `verify` must see the test fail on what was heard on the call. V: a recogniser that fails
is an error, not a failed test. VII: clips are written only next to the user's tests, and `draft-audio` says so.

## An audio test

```yaml
schema_version: 1
test_id: 20261218-154424-4-heard
mode: audio
origin: {call_id: 20261218-154424, rule: heard, event_seq: 4}
clip: {file: clips/20261218-154424-4-heard.wav, sha256: ..., sample_rate: 16000, from_ms: 21500, to_ms: 29300}
caller_lines: ["Yeah. So for spicy dishes, we have chicken karahi for 1450."]   # what was said, by ear
expect:
  - {check: heard, pattern: karahi}
  - {check: heard_number, number: 1450}   # not for this clip: the current settings hear "14 and 15"
approval: {by: ..., at: ..., content_hash: ..., listened: true}
```

`clip` is required in mode `audio` and refused in mode `transcript`. Audio tests take only `heard` and
`heard_number`; transcript tests refuse them. The clip's SHA-256 is part of the content, so a changed clip cancels the
approval, and `run` refuses a clip whose bytes no longer match.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/cases.py` | `AudioClip`, `TestCase.clip`, `HeardCheck`, `HeardNumberCheck`, `Approval.listened: bool \| None` |
| `schema/contracts.py` | `Observation.heard: str` |
| `store/audio.py` | `read_wav(path, track) -> Audio`, `cut(audio, from_ms, to_ms)`, `wav_bytes(audio)`: standard library only |
| `adapters/livekit/audio_file.py` | `read_audio(path, track) -> Audio`: the recorder's Ogg, through PyAV (which LiveKit Agents needs) |
| `regression/draft.py` | `clip_bounds(call, seq, *, from_ms, to_ms)`; `draft_audio(call, seq, *, said, heard, number, clip) -> TestCase` (the command line cuts and writes the clip) |
| `evaluation/checks.py` | judges `heard` (pattern, as `not_said` matches) and `heard_number` (`said_numbers`) |
| `adapters/livekit/audio.py` | `AudioDriver`: blockers, then the clip in 20 ms frames into the recogniser's stream (or `recognize` when it does not stream); final transcripts joined |
| `cli/config.py` | optional `recogniser: package.module:function`, called as `(agent_inputs, started_at)` |
| `cli/main.py` | `draft-audio`; `verify` and `approve --listened` for audio tests; `run` drives each mode and prints them apart |

`draft-audio <call> <event> --said "..." [--heard <pattern>] [--number N] [--from-ms --to-ms] [--audio file --audio-at-ms N]`,
with `--heard`, `--number` or both.
Without bounds the clip runs from the event before the line to the moment the line was final. `--audio` names the
caller's audio for a call whose record has none (order-agent's older calls).

`verify` on an audio test judges the line as it was heard on the call: no recogniser, no cost.

## order-agent

`heads/livekit/replay_target.py` gains `build_stt(agent_inputs, started_at)`: the call's recogniser as
`session_factory` builds it, without the Whisper fallback (a gateway failure must show as an error, not as Whisper's
words).

## Proof (SC-001)

The 18 December clip, from `order-agent/recordings/20261218-154424.wav`, run against:
- order-agent at `67bc25c~1` (frozen worktree), the recogniser built by that tree's own `gateway_stt`;
- order-agent at `feat/voiceregress`.

The test checks `heard: karahi` only. A recogniser that answers with nothing fails the test; one that does not answer
is an error. Each recogniser run uses LiveKit's gateway credit for the clip's length (a few seconds): 10 runs each.

## Review focus

1. Clip bounds against the audio's start in the call: never negative, never past the end.
2. A recogniser that never sends a final transcript: the driver times out and reports an error.
3. Mixed folders: an audio test without a configured recogniser is "could not run", transcript tests still run.
4. `heard_number` on "14, 15" must not read 1415 or 1450.
