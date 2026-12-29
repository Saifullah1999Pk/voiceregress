# How voiceregress was built, in order

Each milestone was built with Spec Kit: `spec.md` (what and why), `plan.md` (how), `tasks.md` (the steps, each
ticked when done) and `research.md` (what was measured, including what did not work). Read them top to bottom; each one builds on the one before.
Decisions that outlive a milestone are in [`docs/decisions/`](../docs/decisions/).

| # | Milestone | What it added | Proof (in its `research.md`) | Release |
| --- | --- | --- | --- | --- |
| 0-1 | [One real failure, end to end](001-first-failure/) | The schema, the call store, `import` / `check` / `draft` / `verify` / `approve` / `run`, transcript replay on LiveKit | A made-up delivery time on a real call: 17 of 20 replays failed before the fix, 20 of 20 passed after | 0.1.0 |
| 2 | [A core others can trust](002-trusted-core/) | Four kinds of rule, redaction on import, exit codes that tell a failure from an outage | A second failure (address before confirming): 40 of 40 failed before, 40 of 40 passed after; no false alarms on 224 saved calls | 0.1.0 |
| 3 | [Recording from LiveKit](003-livekit-recorder/) | A recorder that never breaks a call, and an importer for its folders | Two live calls with a scripted caller: one recorded in full, one with the recorder broken mid-call (the call went on; the record says it is incomplete) | 0.1.0 (proof 0.2.0) |
| 4 | [Original-audio replay](004-audio-replay/) | Audio tests: the caller's own audio through the agent's recogniser | Deepgram heard "tikka" as "pickup" in 10 of 10 replays; local Whisper heard it right in 10 of 10. The planned clip no longer reproduced, so another was used | 0.1.0 |
| 5 | [Pipecat, and a second agent](005-pipecat/) | Pipecat driver and recorder; a made-up clinic agent | The clinic's failure: 0 of 10 passed unfixed, 10 of 10 after the fix; the core did not change | 0.1.0 |
| 6 | [A later step of a reply](006-later-step/) | Tests that start after the agent's tool calls (`already_done`) | 20 of 163 findings on 224 calls were refused before, 0 now. Not met: the two real failures tried did not come back in replay (Milestone 7 found why) | 0.2.0 |
| 7 | [Messages the agent's own code adds](007-code-notes/) | Notes; Gemini's thought signatures recorded and sent back ([ADR-10](../docs/decisions/ADR-10-notes.md)) | A recorded failure came back in 10 of 10 replays with the signatures, 0 of 10 without | 0.2.0 |
| 8 | [Original-audio replay on Pipecat](008-pipecat-audio/) | Audio tests on a Pipecat agent's own recogniser | Two real audio tests: Whisper "small" heard both 10 of 10, "base" misheard both 10 of 10 | 0.2.0 |
| 9 | [Redaction v2](009-redaction-v2/) | `redact.region`: a country's numbering plan finds phone numbers the patterns cut short or missed, and only ever adds to what is replaced | Two numbers in a row get two labels, "415 555 0132" is seen in US; three reviews' sweeps (up to 72,510 texts in eight countries): no digit 0.2.0 removed is left; order-agent's texts unchanged | 0.3.0 |
| 10 | [A country's number next to other digits](010-redaction-neighbours/) | A number only the numbering plan finds is replaced also with digits next to it ("1 415 555 0132", "table 12 415 555 0132"); the call-id warning uses the region | Sweeps of 10 countries: numbers written as their country writes them left 0 times (Milestone 9: up to 150 of 150); 0 of 44,000 texts give back what Milestone 9 replaced; order-agent's texts unchanged | 0.3.0 |
| 11 | [Audio at the speed it was spoken](011-real-time-audio/) | On LiveKit an audio test's clip plays in real time, as on a call; the time limit counts from the clip's end | Through LiveKit's gateway, AssemblyAI and Cartesia lost a clip's second line in 3 of 3 runs pushed at once, and heard both in 3 of 3 with the change; Deepgram's words unchanged | 0.4.0 |
| 12 | [One number, one label](012-one-label/) | With the project's country, a number keeps one label however it is written ("06 12 34 56 78" and "+33 6 12 34 56 78" in `FR`); labels are only ever joined | Example numbers of every country in five writings: one label in 3,285 of 3,305 pairs (0.4.0: 1,599); different numbers of one country joined 0 of 21,508; 120,000 random texts: nothing 0.4.0 joined split; order-agent's labels unchanged | 0.5.0 |
| 13 | [Phone numbers in every digit script](013-every-digit-script/) | A number written in any of Unicode's 68 digit scripts (Devanagari, Bengali, Thai...) is replaced as in ASCII; what 0.5.0 replaced stays replaced | Numbers replaced in ASCII, written in the 64 other scripts: digits left in 0 of 30,150 texts (0.5.0: 8,064); 100,000 random mixed texts: nothing 0.5.0 or the ASCII form replaced is left; order-agent's texts unchanged | 0.6.0 |
| 14 | [Home numbers without their trunk prefix](014-no-trunk-prefix/) | With the project's country, a number written without its leading 0 ("98765 43210" in India, "3001234567" in Pakistan) is replaced when it stands alone | Without the 0, grouped or in one block: 24 of 428 example writings left (before 423), all under 8 digits; 120,000 random runs: nothing replaced before is left; order-agent: one leaked number now replaced; ids and pairs shaped like a number are taken too, measured per country | 0.6.0 |
| 15 | [A tool call Pipecat dropped is not a pass](015-dropped-tool-calls/) | On Pipecat's OpenAI-style services every tool call the model streamed is seen, also one Pipecat dropped (arguments not valid JSON, a second call in one chunk, SambaNova's empty arguments), with what the model wrote | A real Pipecat OpenAI service asking for `book_appointment` with `{"day": "Fri`: before, no call, so `tool_not_called` passed; now the call is seen and the test fails | 0.7.0 |
| 16 | [Every tool call of an Anthropic reply](016-parallel-calls/) | On Pipecat's Anthropic service every `tool_use` block of a reply is seen; Pipecat kept only the last | A real Pipecat `AnthropicLLMService` streaming `book_appointment` then `check_availability`: before, only the second was seen and `tool_not_called` on the first passed; now both, and it fails | not released |

Milestones 0-5 are the engineering plan's; 6-8 came from what the proofs showed: 6 because `draft` refused real
failures, 7 because 6's failures did not come back in replay, 8 because audio tests ran only on LiveKit, 9 to close
Milestone 2's redaction holes, 10 for the holes Milestone 9 left, 11 for Milestone 4's open limit, 12 for Milestone 10's last minor, 13 for a hole Milestone 12's review found, 14 for one found while testing 13, 15 for a limit the README listed since Milestone 5, 16 for one Milestone 15's review found.

After 0.2.0 each of Milestones 1-8 was checked again: every requirement and edge case given code and a test that
fails when it breaks, then an independent review that broke behaviours on purpose (each milestone's `tasks.md`, the
converge tasks, and `research.md`). The fixes they found are in 0.3.0.

## Next

Not started. A new milestone begins as `017-...` here, with its spec before any code.
