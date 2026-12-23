# Research: Original-audio replay on Pipecat

## The proof (SC-002)

Saif's two approved audio tests from the 18 December call (`-16-heard`: "the chicken tikka was for 600 rupees",
`-21-heard`: "for chicken karahi only"), unedited, in a scratch project with `driver: pipecat` and
`recogniser: order_agent.heads.voice.replay_target:build_stt` (order-agent 849ad58): the Pipecat head's own local
Whisper with the menu's names as hints, `ORDER_AGENT_STT=local`. 10 runs each, offline:

| Whisper model | tikka | karahi only |
| --- | --- | --- |
| small (the head's setting) | 10 of 10 passed | 10 of 10 passed |
| base | 0 of 10: "the chicken takeh kabab" | 0 of 10: "for chicken krayon" |
| tiny | 0 of 10: "let's chicken, take a look" | 0 of 10: "for chicken kai only" |

The same test files fail on LiveKit with Deepgram as the call ran it (Milestone 4: "pickup", "thigh"), so one test file
judges either framework's recogniser; only the project's configuration changed. Local Whisper is deterministic here:
each setting heard the same words in all 10 runs.

`git diff` of `src/voiceregress/{schema,store,evaluation,regression}` over this milestone: empty (SC-003).

## Independent review

3 important, 8 minor, confirmed with offline fakes on Pipecat 1.17 and 1.19 (scratchpad `review008`). Fixed test-first:

| Finding | Fix |
| --- | --- |
| A segmented recogniser (Whisper) sends nothing for no words: it waited 45 s, retried, and reported "could not run" (LiveKit judges it "heard nothing") | after the clip the stream ends; the pipeline's end means it transcribed; no words is `heard=""`, a failure |
| A quiet of 1.5 s cut off a later final ("the chicken" without "tikka was for 600"): a false failure | a streaming recogniser is heard when it marks the line finalized (`finalized`, `TranscriptionFinalizedFrame`); a 3 s quiet only for services that never do |
| order-agent with `ORDER_AGENT_STT=groq` would send the clip to Groq and name the wrong model | `build_stt` refuses it with the reason (order-agent) |
| A repeated error was joined 76 times | each error once |
| A recogniser with a fixed sample rate other than the clip's hears it at the wrong speed | refused as a blocker |
| `ORDER_AGENT_SAVE_AUDIO` would write replays beside real calls' audio | never saved in a replay (order-agent) |
| Tests too weak | exact bytes, a late final, the end-of-line mark, no words |

Left: a recogniser that raises in its `start()` still reports the time limit, not its error (Pipecat only logs it);
`blockers` builds the recogniser once more (a model load, a cost, not a wrong verdict); Pipecat's deprecated
`PipelineTask`/`PipelineRunner.run` (the transcript driver has them too; to move before Pipecat 2.0).

After the fixes, Saif's two tests again (3 runs each): small 3/3 passed on both, base 0/3 with the same words heard.
