# Research: An audio test's clip plays at the speed it was spoken

## LiveKit's rule (read in `livekit/agents/inference/stt.py`, 1.9.1)

Once the input has ended (`input_ended`), the gateway client's stream waits on `transcript_timeout`, which each
final transcript resets to `FINAL_TRANSCRIPT_INACTIVITY_TIMEOUT = 3.0` s. So the stream ends 3 s after the last final
once the input has ended, whatever the recogniser still has to say. There is no option for it. Milestone 4 found the
constant and reproduced the loss with a fake; it had not shown on real clips.

## Measured through LiveKit's gateway (2026-12-29)

The clip: Saif's two approved clips (events 16 and 21 of the 18 December call) joined by a pause. A script pushed it
the way the driver did (all at once) or in real time, and logged when each final arrived (`m11_measure.py`, in the
session's scratchpad).

| Recogniser (gateway model) | Pushed at once | In real time |
| --- | --- | --- |
| Deepgram (`deepgram/nova-3`, order-agent's settings) | both lines, all finals within 2.7 s of the input's end; also with a 15 s or 30 s pause, and with 80 s of speech (every final within 3.1 s) | both lines, the same words |
| AssemblyAI (`assemblyai/universal-streaming`) | **first line only**, 3 of 3: its final came 5 s after the input ended, and the stream ended 3 s later | both lines, 3 of 3 |
| Cartesia (`cartesia/ink-whisper`) | **first line only**, 3 of 3 (final at 4.6 s, stream ended 3 s later) | both lines, 3 of 3 |

Deepgram works through the audio faster than it was spoken; AssemblyAI and Cartesia at about the speed it was spoken,
so pushed at once their second final would come after the 3 s had run out. Played in real time, the input ends after
the last line, and the 3 s start only then.

## After the change, through voiceregress's own driver

- The joined clip (`m11_live.py`): AssemblyAI 3 of 3 and Cartesia 3 of 3 heard both lines; Deepgram 2 of 2. Each
  run took 18.8-19.1 s for 15.3 s of audio (the clip, its half second of silence, the 3 s wait).
- Saif's two approved audio tests (`voiceregress run --repeat 3 --interval 8`): Deepgram heard "the chicken pickup"
  and "chicken thigh" 3 of 3 each, as before (the tests fail, as they should until the recogniser hears "tikka" and
  "karahi"). Exit code 1, not 2.

Gateway audio used: about 8.5 minutes of LiveKit's free credit, one connection at a time, 8 s apart.

## Notes from building it

- On Windows `time.monotonic` ticks every 15.6 ms, too coarse for 20 ms frames: the driver uses `time.perf_counter`.
- asyncio schedules sleeps on its own clock, so a sleep can end up to one tick early: the driver sleeps again until a
  frame's time has come, and schedules every frame from the start, so delays never add up.
- The time limit runs on the driver's own clock (a watchdog sleep, not `asyncio.wait_for`), so tests can run a clip
  on a fast clock and still check that the limit starts after the clip.
- The finals are read while the clip plays: a recogniser that fails stops the run then, not after the clip.
