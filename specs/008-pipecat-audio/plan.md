# Implementation Plan: Original-audio replay on Pipecat

**Architecture:** `adapters/pipecat/audio.py`, an `AudioDriver` beside the transcript driver. The recogniser target
returns the agent's own Pipecat `STTService`. The driver runs it alone in a two-processor pipeline,
`[recogniser, collector]`, at the clip's sample rate: `VADUserStartedSpeakingFrame`, the clip in 20 ms
`InputAudioRawFrame`s, half a second of silence, `VADUserStoppedSpeakingFrame`. It joins the final `TranscriptionFrame`s
that come until a short quiet after the first, or the time limit; an `ErrorFrame` is an error. `cli/main.py` builds it
for `driver: pipecat` in audio mode instead of refusing. In order-agent, `heads/voice/replay_target.build_stt` builds
the head's recogniser for a job. **Spec:** `specs/008-pipecat-audio/spec.md`. **Constitution check:** passes; core
unchanged (SC-003).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/audio.py` | `AudioDriver(folders, timeout)`: `mode`, `blockers(case, target)` (clip exists, hash, WAV, an `STTService`), `run(case, target) -> Observation(heard, model)` |
| `cli/main.py` | `build_driver`: pipecat + audio -> the Pipecat `AudioDriver` |
| order-agent `heads/voice/replay_target.py` | `build_stt(agent_inputs, started_at)`: `build_stt(settings, job.brief, menu names)` as the head builds it |

## Review focus

1. A segmented recogniser that never answers; a streaming one that answers after the quiet window.
2. The pipeline always ends, also when the recogniser raises while starting.
3. Clip rate and the pipeline's input rate agree; a stereo clip.
4. The same file passes or fails the same way under LiveKit and Pipecat configurations.
