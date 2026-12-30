# Research: A later step of a reply recorded on Pipecat

Measured 2026-12-30 with Pipecat 1.19, offline: Pipecat's own aggregators, a model (an `LLMService`) that in its
first response says "Let me check." and calls two tools at once through Pipecat's function calling, books a time in its
second (once both answered) and confirms in its third; tools that take half a second.

## Why a record did not say

Pipecat's context adds each parallel call as its own message (with an `IN_PROGRESS` result filled in later), and a
response's words when its aggregation ends, before or after its calls depending on when the text was flushed (in this
pipeline before; ADR-09's records had them after). The record keeps that order, which is what the model saw, but not
which response each step came from, so a finding on the second of two parallel calls looked like a step after the
first call's result.

## Design

The recorder counts `LLMFullResponseStartFrame`s (a broadcast's copy counted once), gives each tool call the response
in which it ran (the next response waits for its result), and keeps each response's words (`LLMTextFrame`s); a text
message takes the earliest response whose words hold it or that it holds (a reply cut short keeps its first words),
and otherwise no number. The importer keeps `response` on turn and tool-call events. When every agent step of a reply
has a number, `draft` judges the failing step's response and gives each earlier response as the model gave it: its
words, its calls, then their results; the schema's rule that `already_done` ends with a result or a note then holds,
and a response that ended with words only is refused. A reply with a step without a number keeps the old rule.

## Measured

The real pipeline's record: "Let me check.", c1 and c2 in response 1, c3 in 2, "Booked." in 3 (the opening, if any,
would be 0 responses before). `argument_said` on the booking: drafted with `already_done` = the words, both calls,
both results; `verify` fails it on the call. On the parallel note call: the first step, nothing already done;
`verify` fails it. A hand-made record in the order ADR-09 saw (words after the results) drafts the same way.
