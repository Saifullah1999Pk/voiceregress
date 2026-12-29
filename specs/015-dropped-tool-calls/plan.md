# Implementation Plan: A tool call Pipecat dropped is not a pass

**Architecture:** all in `adapters/pipecat/transcript.py`, in `TranscriptDriver.run`. Pipecat logs through loguru.
The replay runs inside `logger.contextualize(voiceregress_replay=<id>)`, a context variable that every task the
replay's pipeline starts inherits. A loguru sink added for the run keeps records that carry that id, come from
`pipecat.services`, and say Pipecat failed to parse a tool call's arguments ("Failed to parse function call
arguments", OpenAI base; "Failed to parse tool arguments", AWS Bedrock). If any are kept, the run's observation is an
error naming the drop and the start of the arguments. The sink is removed when the run ends, however it ends.
**Spec:** `specs/015-dropped-tool-calls/spec.md`. **Constitution check:** passes. Adapter only (II); failure is not
error: a replay that cannot be judged is "could not run" (V); test-first (VI); no data leaves (VII): the arguments
shown come from the replay's own model, which saw only the redacted call.

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/pipecat/transcript.py` | `_DROPPED` (the two messages); `TranscriptDriver.run` within `logger.contextualize`, with a sink for the run |
| `tests/test_pipecat_driver.py` | a real `OpenAILLMService` whose stream asks with invalid and with valid arguments; AWS Bedrock's message logged from a fake model; two replays at once; the sink removed after a run |
| `README.md` | the limit replaced by what happens |
| `specs/015-dropped-tool-calls/research.md` | the measurement, the review |

## Review focus

1. Attribution: a record from another replay running at the same time, or from a task Pipecat started outside the
   replay.
2. The sink always removed (an error, a timeout, a cancellation).
3. Arguments shown: their length, and nothing beyond what the model wrote.
4. A Pipecat version whose message differs: the test must fail, not the replay pass.
