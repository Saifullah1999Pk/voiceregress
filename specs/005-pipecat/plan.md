# Implementation Plan: Pipecat, and an agent that is not order-agent

**Architecture:** a Pipecat adapter beside the LiveKit one, with the same two parts. The recorder is a Pipecat
observer: it sees every frame without being in the pipeline, so it cannot hold a frame up or break the call. It writes
the recording folder the LiveKit recorder writes (format "voiceregress 1"); the folder reader moves from the LiveKit
adapter to `adapters/folder.py`, shared, and names the framework from `recording.json`. The transcript driver runs the
agent's own model service once, in a three-processor pipeline (errors, the model, its reply), with the methods that
run tools replaced on that copy (`run_function_calls`, `_run_function_call`, and in Pipecat 1.19 the extensions' path).
**Spec:** `specs/005-pipecat/spec.md`. **Constitution check:** passes. II: Pipecat stays in `adapters/pipecat`;
FR-001 is checked by `git diff`. VII: the example's calls are made up; no real audio.

## Files and interfaces

| File | Holds |
| --- | --- |
| `adapters/folder.py` | `RecordingSource` (moved; `adapters/livekit/recording.py` re-exports it), `Recording.framework` (default `livekit`) |
| `adapters/pipecat/recorder.py` | `CallRecorder(folder, *, agent_name, agent_inputs, agent_version)`: a `BaseObserver`; `on_push_frame` writes new context messages (as items) and caller audio; `finish()` |
| `adapters/pipecat/transcript.py` | `TranscriptDriver`: target returns `ReplayAgent(llm, context)`; history and caller lines become the context's messages; one `LLMContextFrame`; text until `LLMFullResponseEndFrame`; tool calls from `run_function_calls` and `_run_function_call` (the last step of every path to a tool), which never run them |
| `cli/config.py`, `cli/main.py` | `driver: livekit \| pipecat`; `build_driver` picks the adapter |
| `examples/clinic/` | a clinic booking agent on Pipecat and Gemini (`agent.py`), a scripted caller (`call.py`) that records a call, `voiceregress.yaml` |
| `docs/new-agent.md` | the guide |
| `pyproject.toml` | extra `pipecat = ["pipecat-ai[google]>=1.17,<2"]` |

Items written by the Pipecat recorder have the LiveKit item shape the reader already knows: `message` (role, content,
created_at), `function_call` (call_id, name, arguments), `function_call_output` (call_id, output, is_error). The OpenAI
message format of Pipecat's context maps onto it one to one.

## The example's failure

The unfixed clinic agent may book without checking the time is free. Rule: `required_first` (`book_appointment` needs
`check_availability` to have succeeded). The fix: a prompt step. Measured with Gemini's free quota, 10 runs each.

## Review focus

1. Frames seen many times (`first_push`), a context replaced or trimmed mid-call (write only what is new; never twice).
2. Parallel tool calls in one message; a tool call with no result.
3. The replay's pipeline always ends: an error, a model that never answers, a reply with only tool calls.
4. Whether `run_function_calls` is the only way Pipecat 1.17 services run tools (check the source).
