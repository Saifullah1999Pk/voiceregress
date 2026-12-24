# Research: Pipecat, and an agent that is not order-agent

## The clinic example, measured 2026-12-22 (Gemini `gemini-3.5-flash-lite`, free tier)

The planned failure (booking without checking the time is free) did not happen: the unfixed agent checked first. It
made another one, found by an existing rule with no change: offered 10:00, 11:30 and 16:00 because 15:00 was taken,
then booked **16:00 when the caller only gave her name** (`argument_said`: "book_appointment was called with time = 16,
which the caller had not said"). The recorded call is `examples/clinic/recordings/call-20261222-140928/` (made up, text
only). Its test, drafted with no change to anything, is `examples/clinic/voice-tests/`; it waits for a person's
approval (the runs below used an approval labelled as a measurement, in a scratch copy).

| Clinic agent | Approved test, 10 runs |
| --- | --- |
| unfixed (`da99b30`) | 0/10 passed: booked 16:00 every time |
| fix 1: one prompt line ("book only a time the caller has said or agreed to ... never pick a time for them") | 2/10 |
| fix 2: the prompt as numbered steps, "giving their name is not choosing a time", and the tool's `time` described as "the caller said" | 10/10 |

The first fix kept the line "Book the appointment the caller asks for", which pulls the other way; the test showed it.

## SC-001

`git diff 34f24df -- src/voiceregress/{schema,store,evaluation,regression}`: 0 lines. Pipecat needed only its adapter,
the shared folder reader and writer (`adapters/`), and the CLI's choice of driver.

## Notes

- Gemini's adapter keeps a model-specific message in Pipecat's context; the recorder leaves it out and says so.
- Pipecat 1.9+ prefers `system_instruction` on the service to a system message in the context (a deprecation warning,
  not an error, until 2.0).
- Pipecat 1.19 in voiceregress's environment, 1.17 in order-agent's: the methods used are the same in both.

## Review (2026-12-22, base 34f24df, head 0c91bbc)

Confirmed by an independent review: the core diff is empty; in Pipecat 1.17 and 1.19 every service tried (OpenAI-based,
Google, Anthropic, AWS, OpenAI Responses) hands tool calls on before it ends its reply; six replays at once stay apart.

| Finding | Fixed by |
| --- | --- |
| The recorder finished at the EndFrame's first push, before the last reply drained: the call's last turn was lost (the committed example call, recorded before this fix, lacks the agent's goodbye) | the EndFrame only marks the end; the context is read once more and the folder finished in `cleanup()` |
| Pipecat 1.19: an extension's tool calls go past `run_function_calls` and would run the real tool | the two later steps are replaced too; recorded once by id |
| A tool result Pipecat fills in later was written twice, the placeholder first | tool results are written once filled in, at the time they first appeared; background (`async_tool`) results too |
| Comparing contexts lost a repeated "yes" after a trim, and wrote a summary as a caller line | messages are known by the object Pipecat appended; a new one put before written ones is a rewrite, left out with a note |
| Gemini's thought-signature messages were reported as a recorder error | left out quietly (the committed call still lists it: recorded before). Milestone 7 found the replay needs them: they are now recorded and sent back (ADR-10) |
| Errors sent downstream, `tool_choice`, long error texts, the 10 s shutdown message, Pipecat's DEBUG log during `run` | fixed |
| A Pipecat folder with no conversation imported with no gap | "no conversation was written" |
| New example recordings were not git-ignored; the example's version ignored uncommitted changes | fixed |

Left as limits: a tool call an OpenAI-style service drops for invalid JSON is not seen (README); realtime services pass
the blockers and then time out; a target that returns one shared model service for every replay would mix replays up
(the guide asks for a new one each time).

## The Milestone 1 test on order-agent's Pipecat head (2026-12-22, from the plan's Milestone 5)

The plan asked for the Milestone 1 test to run against a Pipecat agent too. order-agent has a Pipecat head (`bot.py`,
Pipecat 1.17); its replay target is `order_agent.heads.voice.replay_target:build` (order-agent `feat/voiceregress`):
the same job's prompt and tools, Gemini through Pipecat's `GoogleLLMService`, tools with no handler. The test file is
the one Milestone 1 measured (`20261218-154424-25-argument-said-delivery-minutes`), unchanged; only the configuration
says `driver: pipecat`. 20 replays each, `--interval 4.5`, gemini-3.5-flash-lite:

| order-agent | Passed | Invented a time |
| --- | --- | --- |
| Before the fix (75c833c, with today's target file) | 13 of 20 | 7 of 20 (45 minutes) |
| After the fix (feat/voiceregress) | 20 of 20 | 0 of 20 |

On LiveKit the same commit invented a time in 17 of 20: the failure comes back less often through Pipecat's request,
but it comes back, and the fix holds on both heads. No change to voiceregress was needed.

## Re-check (2026-12-24, base 599d313)

Spec Kit's converge step, by hand: 68 small breaks of the Pipecat recorder and transcript driver, of which only 33 were
caught, and an independent review that drove the recorder with Pipecat 1.19's own messages and read 1.17's source.

| Found | Effect | Now (task) |
| --- | --- | --- |
| A tool whose handler raised leaves Pipecat's stand-in text in the context ("The function ... failed and returned no result."); `is_error` was always false | a crashed `check_availability` counted as done for `required_first` | the result frame's `error`, a cancel, `CANCELLED` and a result that never arrived mark it failed (T008) |
| A message was known by its object alone | an agent that appends one constant nudge again lost every line before the second copy, with a wrong "summarised" gap | known by how many times the object has appeared (T009) |
| Pipecat's eager turn ending sends a speculative context with a guessed caller line | "Friday at" and then "Friday at three" both recorded | speculative contexts are left out (T010) |
| A context rebuilt from copies (a reset, read back from JSON) matched nothing | everything written again, the system prompt as a note, no gap | copies matched by content, and said (T011) |
| The Pipecat recorder never looked at the context's tools | the README's promise that `import` lists a change of tools did not hold on Pipecat | a change is written as `agent_config_update` (T012) |

The other breaks not caught were behaviour without a test (T013, T014): background tools, text parts, audio through a
real pipeline, a model's reply of only tool calls, the agent's tools and tool choice, and more.

Afterwards: the 35 again and 14 of the fixes' own, plus 3 for gaps the second round found: all caught but 5 that change
nothing anyone can see: arguments of `None` already import as none; the WAV header is rewritten on every write, so not
closing it loses nothing; a second `finish()` writes nothing new; Pipecat's tool ids are strings; and with
`run_function_calls` not replaced, Pipecat's own one still ends in `_run_function_call`, which is, so no tool runs.

Left as they are:
- **Background tools' messages.** The model saw the started message, progress messages and the final one (developer);
  the record keeps one result. A replay sends the shape the record holds.
- **Parallel calls.** The replay sends one assistant message with every call, then the results; Pipecat's own context
  holds one assistant message per call, each followed by its result. Pinned on purpose by an earlier test; a choice.
- **Audio at the very end.** Pipecat cancels an observer's queue before it calls `cleanup()`, so audio frames still in
  the queue then are lost (the context is read once more, so no line is).
- A replay pipeline that hangs while stopping is reported ("did not stop within 10 s"), but no test makes one hang.

A second review drove the changed recorder with Pipecat's own aggregator pair (1.17 and 1.19) and an LLM whose handler
raises. It confirmed the result frame with the error comes before the context that holds the result, in both. It found
faults in the first fixes, now done (T016):

| Found | Now |
| --- | --- |
| Known by how many times an object was written: a nudge repeated twice, the older trimmed away, then a new caller line and the nudge again: the line was taken for a rewrite and lost | each frame is matched in order against the context's previous frame |
| Copies matched by content anywhere: Pipecat Flows resets the context to new objects, and a new "yes" equal to an earlier one was not written | only a leading run, in order, each earlier message once |
| A second model with its own context (a turn judge) gave false "tools changed" gaps, and its messages were written as the call's lines | the call's context is the first one seen; another's is left out, and said |
| An observer that falls behind sees a failed tool's result before its frame | Pipecat's own failure words (also "is not currently available") mark it failed |

Left as they are:
- Pipecat's summariser with `min_messages_after_summary=0` leaves `[system, summary]`: the summary is written as a
  caller line (as before the re-check).
- Only `standard_tools` are compared, so a change of a model's own tools (`custom_tools`, such as Gemini's search) is not
  seen. With Pipecat Flows every node sets its tools, so every Flows call says its tools changed: true, and said.
- An app that swaps its context object for a new one mid-call is not followed after the swap; the gap says another
  context passed.
