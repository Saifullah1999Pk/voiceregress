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

## Re-check (2026-12-24, base 39c23ac)

A converge pass (every requirement, scenario and edge case against the code), an independent review run offline on
Pipecat 1.19 with fake recognisers, and small breaks of the driver: 38 at first (16 not caught), then 29 on the
re-checked driver.

| Found | Effect | Now (task) |
| --- | --- | --- |
| A segmented recogniser (Whisper) that never answers: the driver waited for the pipeline's end, with no time limit | the run hung for ever; one that answered after the time limit still counted | its own transcription is followed on the service (`run_stt`); the driver waits for it and for its words to arrive, at most the time limit, then cancels the pipeline: "no final transcript within N s" (T005) |
| A segmented recogniser whose `start()` raises (a missing model file) | Pipecat only logs it: `heard=""`, a failed test, where the recogniser could not run | the transcription never ends: "could not run" at the time limit (T005) |
| A pipeline that does not stop when cancelled | the run waited for it | at most 10 s, then "the replay's pipeline did not stop within 10 s" (T005) |
| Google and Azure mark every final `finalized`, not only the last | the driver stopped at the first one: "the chicken tikka" without "was for 600", a false failure | a final marked finalized ends the line after a short quiet (0.75 s) that a later final restarts (T006) |
| The sample-rate blocker refused every service with a fixed rate | a streaming service such as Deepgram at 8 kHz was refused, though it resamples what it is given | only a segmented service, which buffers the clip as it comes, is refused (T007) |

Pinned (T008): trimmed and empty finals; an error sent downstream; a clip at 8 kHz and a stereo clip reach the
recogniser whole at their own rate; the last frame padded; the model's name (`_settings.model`, else `model_name`);
a recogniser that cannot be built at run time; every blocker (no clip, not a WAV, a changed clip, could not be built,
not an STT service); the configured `timeout` reaching the driver; quiet timings (a final marked finalized ends the
line within 2.5 s). Docs (T009): `docs/new-agent.md` says the recogniser target returns a Pipecat STT service with
`driver: pipecat`; the README's time limit is `timeout`; the plan's waiting and blockers.

Afterwards: of the 29 breaks of the re-checked driver, all are caught but 2 equivalent ones: the mode check in
`blockers` (the schema refuses a clip in a transcript test, and requires one in an audio test) and a time-limit check
the wait already makes (removed). Three needed a test first (T008): a pipeline that does not stop, a Whisper word
that arrives after its transcription has ended, and the short quiet after a finalized final.

The earlier "Left" line is corrected: a recogniser that raises in its `start()` now gives "could not run" at the time
limit for both kinds (not its own error: Pipecat only logs it).

Limits:
- A streaming service that marks no final finalized is heard 3 s after its last final; a slower final after that is
  cut off. Measuring real services' gaps needs live runs.
- The time limit and the quiets are real time: the module's tests take about 50 s.
- `blockers` still builds the recogniser once more; Pipecat's deprecated `PipelineTask`/`PipelineRunner` stay (both
  drivers; to move before Pipecat 2.0).

Second review (of the re-checked driver, against Pipecat 1.19 and 1.17's source): nothing important; Whisper's
`run_stt` is called on the instance (so it is followed), its errors travel upstream, `_init_sample_rate` is the
service's fixed rate, a `start()` failure is only logged, and a normal run leaves no task behind. Four minor, fixed
test-first (T010) or answered:

| Found | Now |
| --- | --- |
| A Whisper word still on its way to the collector at the time limit gave `heard=""`: a failed test for a slow recogniser | could not run ("no final transcript within N s") |
| A streaming line finalized with no words (Deepgram's empty finalize answer) gave "no final transcript within 30 s" after 0.75 s | a hearing of nothing, as Whisper's no words and LiveKit's |
| A pipeline that failed was waited for until the time limit, and its error lost | could not run at once, with its error |
| `_follow`'s count of words was not seen by any test of a whole run; a start failure's test took any error | a test whose words never arrive; the start failure's test names the time limit |
| A pipeline that does not stop is left running after the verdict | left so: cancelling the runner would not stop it sooner (Pipecat waits for the cancel again inside); Pipecat gives up on it itself (20 s by default) |
