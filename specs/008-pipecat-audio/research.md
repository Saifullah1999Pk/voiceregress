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
