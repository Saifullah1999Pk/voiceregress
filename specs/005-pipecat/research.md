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
