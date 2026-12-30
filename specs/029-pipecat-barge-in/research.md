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
- The first-speech mute lost nothing here: Whisper keeps the audio from before the speech it is told of, so its next
  segment took in the muted "Hello". Only a replay shows such things.
- Whether the agent spoke before the clip changes the result, as LiveKit's warm-up does: the replay has the agent
  speak a moment before the clip when it had. Pipecat's strategies hold a state, not a clock, so a moment is enough.
