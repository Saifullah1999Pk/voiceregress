# Implementation Plan: An audio test's clip plays at the speed it was spoken

**Architecture:** all in `adapters/livekit/audio.py`. `AudioDriver._hear` pushes frame *n* when `clock()` reaches the
start plus *n* x 20 ms (sleeping until then, so drift does not add up), then ends the input and reads the finals as
today. `run` waits for `timeout` plus the clip's playing time. The clock and the sleep are constructor arguments
(`clock=time.perf_counter`, `sleep=asyncio.sleep`) so that unit tests run a clip in no time and check the pacing exactly.
**Spec:** `specs/011-real-time-audio/spec.md`. **Constitution check:** passes. Adapters only (II); no network in unit
tests (VI); a claim about real recognisers comes from counted runs (VI); no data leaves beyond what a run sends today
(VII).

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/livekit/audio.py` | `AudioDriver(folders, timeout=30.0, *, clock=time.perf_counter, sleep=asyncio.sleep)`; paced push in `_hear`; the run's limit is `timeout + clip seconds` |
| `tests/test_audio_driver.py` | a stand-in for LiveKit's gateway client (a recogniser at the speed of speech; ends 3 s after the last final once the input ended); pacing; the limit after the clip; a failure while playing |
| `README.md` | audio tests take as long as their clip; "Version 0.3" |

## Review focus

1. Drift: frames scheduled from the start, not by adding sleeps.
2. A recogniser that errors or closes while the clip plays: the run stops then, not after the clip.
3. The time limit with a long clip (longer than `timeout`).
4. Cancellation (the run's limit) while sleeping between frames: the stream is still closed.
5. Existing tests that relied on an instant push still mean what they meant.
