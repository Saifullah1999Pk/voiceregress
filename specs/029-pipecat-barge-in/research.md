# Research: Replay a barge-in on Pipecat

## Where Pipecat loses words said over the agent

Pipecat's user aggregator (`LLMUserAggregator`) takes `user_mute_strategies`: always while the agent speaks
(`AlwaysUserMuteStrategy`), during its first speech (`FirstSpeechUserMuteStrategy`), until its first speech ends
(`MuteUntilFirstBotCompleteUserMuteStrategy`), during tool calls (`FunctionCallUserMuteStrategy`). While muted, the
aggregator drops the caller's audio, voice-activity and turn frames and transcripts (`_maybe_mute_frame`). The
strategies follow the output transport's `BotStartedSpeakingFrame` and `BotStoppedSpeakingFrame`. The recogniser sits in
front of the aggregator and still gets the audio, so an audio test (the recogniser alone) hears words the agent never
got. In Pipecat 1.17 the aggregator runs voice detection only when given an analyser (`vad_analyzer`); later versions
add Silero by default. It sends its voice-activity frames both ways, so a segmented recogniser in front of it (Whisper)
is told when the caller speaks.

## Spike

`[clip, Whisper base, user aggregator with Silero, agent, collector]` on Pipecat 1.17 (ai-receptionist's environment),
a 4 s line made with Windows' speech voice ("Hello, I would like to book a cleaning on Friday morning."), the clip 0.5 s
into the run, the agent's speaking frames sent upstream and downstream after the aggregator. Heard: the caller's
messages in the aggregator's context.

| Mute | Agent speaks (s from the clip) | Heard |
| --- | --- | --- |
| none | 0.0-2.0 | "Hello" / "I would like to book a cleaning on Friday morning." |
| first speech | 0.0-2.0 | "Hello, I would like to book a cleaning on Friday morning." |
| always | 0.0-5.0 | nothing |
| until the first speech ends | 3.0-3.5 (its first speech) | "a cleaning on Friday morning." |
| until the first speech ends | 3.0-3.5, having spoken before the clip | "Hello" / "I would like to book a cleaning on Friday morning." |

- Muting loses words, and how many depends on the strategy and the agent's times: the replay has to go through the
  call's own aggregator.
- (Corrected after T007.) The spike timed the agent from the script's import and the clip from the pipeline's start,
  about 0.9 s apart, so its agent spoke earlier against the clip than the table says; the first-speech row's "nothing
  lost" came from that. A segmented recogniser keeps only a short rolling buffer before a speech start (for the
  voice detector's delay), so it does not bring back a muted phrase. The driver keeps both on one clock: its
  measurements below are the ones to trust.
- Whether the agent spoke before the clip changes the result, as LiveKit's warm-up does: the replay has the agent
  speak a moment before the clip when it had. Pipecat's strategies hold a state, not a clock, so a moment is enough.

## Measured through the driver (T007)

`SessionDriver` from this branch, installed in ai-receptionist's environment (Pipecat 1.17, faster-whisper), Whisper
`base` on CPU, Silero voice detection in the user aggregator, the 3.9 s spoken line as the clip, two runs each (the
same both times), free and offline:

| Mute | Agent speaks (from the clip's start) | Heard |
| --- | --- | --- |
| none | 0-2.0 s | "Hello, I would like to book a cleaning on Friday morning." |
| while the agent speaks | over the whole line | nothing (a failure) |
| while the agent speaks | 0-1.5 s | "like to book a cleaning on Friday morning." |
| until its first speech ends | its first speech, 2.5-3.0 s | nothing |
| until its first speech ends | 2.5-3.0 s, having spoken before the clip | "Hello I would like to book a cleaning on Friday morning." |
| during its first speech | its first speech, 0-2.0 s | "a cleaning on Friday morning." |

A test with `heard: hello` passes the first and fifth, and fails the others, each saying what was heard. The same clip
as an audio test (the recogniser alone, `AudioDriver`) heard the whole line (measured once).
