# Research: A tool call Pipecat dropped is not a pass

Measured 2026-12-29 with Pipecat 1.19.0, offline.

## The limit

When the arguments a model streams for a tool call do not parse as JSON, Pipecat's OpenAI base service
(`services/openai/base_llm.py`, the base of 24 services) logs `"{service}: Failed to parse function call arguments:
{arguments}"` as a warning and leaves the call out. AWS Bedrock (`services/aws/llm.py`) logs `"Failed to parse tool
arguments: {arguments}"` and does the same.

A real `OpenAILLMService`, its stream faked to ask for `book_appointment`:
- with `{"day": "Friday"}`, the replay recorded the call;
- with `{"day": "Fri`, it gave no error, no tool call and no words. The test case's `tool_not_called` check on
  `book_appointment` passed.

## First design, and its review

The first build watched Pipecat's log during each replay, keeping only its own records by a context variable. It
made a drop "could not run". The independent review found:

- **Important, retries hide a drop.** "Could not run" is retried, twice. A model that drops the call once and then
  answers in words passes with no trace. When it drops every time, CI reads exit 2 as an outage.
- **Important, the log is shared.** OpenAI Responses and Google interactions log the same words but keep the call. A
  correct failure became "could not run".
- **Important, agent code can break it.** Agent code calling `logger.remove()` (Pipecat's own runner does) crashed the
  run and hid the drop. `logger.disable("pipecat")` hid it too.
- **Important, other silent drops.** Pipecat reads only the first tool call of a streamed chunk. SambaNova skips a call
  with empty arguments. Anthropic keeps only the last `tool_use` block of a reply. Arguments that are valid JSON but not
  an object were turned into an object (`[["day", "Friday"]]` gave `{"day": "Friday"}`) or crashed the run (`"x"`,
  `5`).
- **Minor**: untested mutations and wordings; the raw arguments shown in the reason.

## Design, after the review

The model's stream is read instead of the log. Pipecat's OpenAI-style services get it from `get_chat_completions`,
which the replay wraps on the agent's own service. Every tool call in every chunk is noted by index: id, name and
arguments. Everything else (`async with`, `close`) is forwarded to the real stream. After the reply, a noted call
Pipecat did not hand on is added to the observation by its name. Its arguments are parsed, or kept as the model wrote
them under `(arguments not a JSON object)`; arguments that are valid JSON but not an object are kept the same way,
on every service.

The model asking for a tool is what it did, so the test judges it:
- `tool_not_called` fails;
- a check on its arguments fails;
- a plain `tool_called` passes, because it tests what the model asks for (README).

Nothing is an error, so nothing is retried. Each replay wraps its own service, so replays at the same time do not mix.
There is no log, so no agent code can switch it off.

Not covered, and listed in the README: AWS Bedrock (its own stream, `converse_stream`) and Anthropic's tool calls
before the last one in a reply (its own stream).

## Tests

9 new tests in `tests/test_pipecat_driver.py`, all with a real `OpenAILLMService` (or SambaNova's) fed a fake
stream:
- invalid arguments: seen, and `tool_not_called` fails;
- valid arguments: seen once;
- `"x"`, `5` and a list kept as written;
- two calls in one chunk;
- SambaNova's empty arguments;
- the stream still opened and closed;
- two replays at once.

7 failed against `main`. The first build's tests were replaced, with the reason written in the file. Each of these
mutations is caught: no dedupe of handed-on calls, invalid arguments read as empty, non-object arguments made an
object, only the first call of a chunk read, `async with` not forwarded, `close` not forwarded.
