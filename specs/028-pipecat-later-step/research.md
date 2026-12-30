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

## Design (after the review)

The first design numbered the model's responses from Pipecat's response-start frames and matched each text message to
a response by its words. The review broke it (2 critical, 5 important): words of an answer cut before it was spoken
were claimed by a later message holding them; realtime models push no start for some answers and two for others; a
second model's frames were counted; results the model had not read yet went into `already_done`. Each drafted a test of
the wrong step, which `verify` then accepted.

The recorder now writes, with every item, the request to the model at which it was first in the context
(`seen_at`): a context going to the model (from the user's aggregator, or back up after tool results) is a request;
the assistant aggregator passing it on downstream is not (in Pipecat 1.19 it does, after each answer), and what is
written then is first read at the next request, as is what is written at the call's end. An agent step seen at request
n was the model's answer to request n - 1; a result or a note seen at n had been read by it. No text is matched and no
start frame counted. A realtime model (Pipecat's `LLMServiceMetadataFrame.is_realtime_service`) leaves the call
unnumbered; a second model's context is no request of the call. When every event of a reply has a number, `draft`
judges the failing step's answer and gives what the model had read by then, each earlier answer as the model gave it
(words, calls, then what it read next), so `already_done` ends with a result or a note; an answer that ended with
words alone is refused, and a result read only later leaves its call without one, which `draft` refuses.

## Measured

The real pipeline's context frames: the user's aggregator to the model (request 1); the assistant aggregator on to
the end of the pipeline (an update: not a request); back up to the model after both results (request 2) and after the
booking's (request 3); on to the end again. The record: the caller at 1; "Let me check.", c1, c2 and their results at
2; the booking and its result at 3; "Booked." at the call's end (4). `argument_said` on the booking drafts with the
words, both calls and both results as `already_done`, and `verify` fails it on the call; on the parallel note call it
drafts as the first step and verifies.

## Re-review of the redesign

0 critical, 2 important, 5 minor. The redesign fixed every critical and important finding of the first review.
- **Important: a model that answers without a new request** (OpenAI Live and Soniox Omnio leave
  `is_realtime_service` off on purpose; their service gives tool results straight to the API): a call after a result
  shared the earlier one's number. Now the recorder counts the model's answers too (`LLMFullResponseStartFrame`, which
  both push): one that begins with no request pending stops the numbering for the rest of the call, and says so. A
  failover that sends the request again counts the same way: refused, never a wrong step.
- **Important: words the agent's own code spoke** (a filler said with `TTSSpeakFrame`) took the model's next number,
  so a finding on them drafted as the model's step and verified but could never fail. Such a message, or one cut short
  of it, now has no number, and its reply keeps the old rule.
- Minor: a test pins a context sent straight to the model; the README names the models it does not number. Not
  changed: history is not checked against the numbers; a context the app queues itself, or a second assistant
  aggregator sharing the call's context, is not counted (two answers would share a number: the words-only refusal and
  the result checks catch most).

## Second re-review

0 critical, 2 important, 5 minor.
- **Important: OpenAI Live and Soniox push an answer's start only for spoken turns**, so a call made right after a
  result (answered with no new context) still shared the earlier call's number. Now the recorder keeps which
  announcement (`FunctionCallsStartedFrame`, which Pipecat sends for each answer's calls together) each call came in:
  a write holding calls of two announcements means two answers with no request between, and numbering stops, with a
  note. (The third check found this incomplete; see below.)
- **Important: code words that open a reply** (a filler before the model's first words) are still taken for the
  model's first step. This was so before the milestone and is so on LiveKit; marking such turns in the record is a
  change for both frameworks, so the README now says it plainly instead of claiming otherwise.
- Minor, fixed: a `TTSSpeakFrame` that never goes in the context (`append_to_context=False`) takes no message; the
  code's pending words are dropped at the caller's next line; tests pin that a filler takes one message only.
- Minor, accepted (each refuses, never drafts a wrong step, or needs identical text from code and model): a failover's
  retry or a speculative answer start stops the numbering; the model saying exactly the filler's words before the
  filler's own message is written swaps the two; a request never answered leaves the next answer counted as asked.

## Third check

0 critical, 2 important, 3 minor.
- **Important: the two answers' calls can be in different writes.** The assistant's aggregator writes the context at
  a turn's end without a request, so the first call and its result could be written, and the second answer's call
  later, both numbered as one answer. Checking inside one write was not enough.
- **Important: OpenAI Live and Soniox announce each call alone**, so one announcement is not one answer on exactly
  those services; and a call written after a later request took that request's number.
- Both fixed with one rule: each announcement records the request it answered. A second announcement for the same
  request (two answers with no request between, or calls announced one by one) stops the numbering, across writes; a
  call written after a later request than its announcement's stops it too. Each says so in a note. On OpenAI Live and
  Soniox, a reply with parallel calls is therefore refused: safe, never a wrong step.
- Minor, fixed: pending code words are cleared after the write is numbered, so a filler written with the caller's next
  line stays the code's; the README says a filler puts its reply's later steps on the old rule, and that one after a
  note is taken for the model's.
- Minor, not needed here: a later answer using a call id again (servers that number calls from `call_0`). A record
  cannot hold one id twice on any framework (the schema refuses it), so such a call does not load today: a separate
  limit, noted for later.

## Fourth check

0 critical, 1 important, 2 minor. The third check's fix closed both its findings, with no false stop in a normal
pipeline (OpenAI, Anthropic, Google and AWS announce once per answer, after its start; the push of the results waits
for every parallel call).
- **Important, fixed: on OpenAI Live and Soniox a parallel call can be announced after the first call's result went
  back** (a fast tool), as the first announcement for that request, so it took the next number. An announcement with
  no answer begun since the request now stops the numbering too. Every non-realtime service begins its answer before
  announcing its calls, so this stops nothing there; Live and Soniox begin only spoken answers, so a reply of theirs
  with tool calls is refused, as the README says.
- Minor, accepted and in the README: with interruptions turned off, the caller's next line can be a request while
  the model's answer still streams; that answer's call then takes the later number. Catching it would need each
  answer's end, which an interruption does not give cleanly, so the rule would stop numbering on ordinary barge-ins.
- Minor, fixed: a README line past the 120-column wrap.
