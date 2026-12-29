# Research: A tool call Pipecat dropped is not a pass

Measured 2026-12-29 with Pipecat 1.19.0, offline.

## The limit

When the arguments a model streams for a tool call do not parse as JSON, Pipecat's OpenAI base service
(`services/openai/base_llm.py`, the base of 24 services) logs `"{service}: Failed to parse function call arguments:
{arguments}"` as a warning and leaves the call out. AWS Bedrock (`services/aws/llm.py`) logs `"Failed to parse tool
arguments: {arguments}"` as an error and does the same. Google's interactions service keeps the call with its first
arguments, so voiceregress sees it.

A real `OpenAILLMService`, its stream faked to ask for `book_appointment`:
- with `{"day": "Friday"}`, the replay recorded the call;
- with `{"day": "Fri`, it gave no error, no tool call and no words. The test case's `tool_not_called` check on
  `book_appointment` would have passed.

## Design

The log line is the only sign of the drop: the loop that drops the call never hands it on, and the line does not name
the tool. So the replay watches Pipecat's log while it runs. A plain watcher would also see replays running at the
same time: transcript tests repeat with `asyncio.gather`. So each replay runs inside `logger.contextualize` with its
own id. Every task its pipeline starts copies that context variable, and the watcher keeps only records that carry
the id. A dropped call makes the replay "could not run", naming the drop and the first 80 characters of the arguments.
A failure was not chosen, because the call cannot be judged: the log does not say which tool it was.

## Tests

7 new tests in `tests/test_pipecat_driver.py`; the 3 about drops failed before the change:
- the real OpenAI service with invalid arguments ("could not run", with the arguments) and with valid ones (the call
  is seen);
- two replays at once, one of them dropped (only that one could not run);
- Bedrock's message, logged as from its module;
- Bedrock's message checked against the installed Pipecat's source, so an upgrade that changes it fails a test;
- no log sink left after a replay, also after a timeout.

Five mutations were each caught: no replay id, the sink kept, no context, the drop ignored, only the OpenAI message.

Not covered: the Pipecat recorder has the same blind spot on a live call. A recorded call's gap is for the team to
read; a replay's pass is what a team trusts.
