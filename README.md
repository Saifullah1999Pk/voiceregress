# voiceregress

Turn a voice agent's real failed calls into regression tests.

When a voice agent gets a real call wrong, someone fixes the prompt and tries a few calls by hand. Nothing keeps the
mistake from coming back after the next change. voiceregress takes the recorded call, finds the moment it went wrong,
and makes a test that replays that moment against your agent.

`voiceregress` is a working name. Version 0.25, an early version: transcript and audio replay, the two chained, and
barge-in replay, on LiveKit Agents and Pipecat, recorders for both, five kinds of rule. To plug in your own agent, read
[docs/new-agent.md](docs/new-agent.md) and the small example in [examples/clinic](examples/clinic).

## Install

```console
pip install "voiceregress[livekit] @ git+https://github.com/Saifullah1999Pk/voiceregress@v0.25.0"
```

Use the `pipecat` extra for Pipecat agents. Python 3.12 or newer; LiveKit Agents 1.9 to 1.x and Pipecat 1.17 to 1.x. CI
runs the tests on the oldest of each (1.9.0, 1.17.0) and the newest, besides the locked versions.

## How it works

1. **Import** a recorded call: a folder from the recorder below, or a file in the call format
   (`schemas/call-record-v1.json`). Phone numbers, and the names, addresses and emails the agent passed to its tools,
   are taken out first.
2. **Check** it. Rules are plain code; you name your own tools in the configuration.
3. **Draft** a test from a finding. It holds the conversation up to the failure, so it runs without the call.
4. **Verify** that the test fails on what the agent did on the original call. A test that passes there is useless.
5. **Approve** it. A person's name and a hash of the content go into the file. Any later edit cancels the approval.
6. **Run** it, as often as you like.

```console
voiceregress import call.json
voiceregress check 20261218-154424
voiceregress draft 20261218-154424 1
voiceregress verify voice-tests/20261218-154424-25-argument-said-delivery-minutes.yaml
voiceregress approve voice-tests/20261218-154424-25-argument-said-delivery-minutes.yaml --by "Your name"
voiceregress run --repeat 20 --interval 5
```

`run` exits with 0 when everything passed, 1 when a test failed, and 2 when a test could not run (provider down, not
approved, agent could not be built). CI can tell a regression from an outage. On Pipecat a tool call the model asked for
is judged also when Pipecat dropped it or could not read it, on its OpenAI-style, OpenAI Responses, Anthropic, AWS
Bedrock and Google interactions services: its arguments, when they are no JSON object, are kept as written under
`(arguments not a JSON object)`. A reply the model never finished could not run, since what it was asking for is
unknown: one cut off at a limit (OpenAI-style `length`, Anthropic and Bedrock `max_tokens`, Gemini `MAX_TOKENS`), a
Gemini stop for anything but a normal end or a withheld reply, a Google interaction that did not complete or whose
stream never said how it ended, or a stream that broke off. Pipecat only logs these. A reply cut off after a whole tool
call could not run too, as what came after it is unknown; an agent whose token limit cuts its replies every time sees it
in every run.

## Setting it up

`voiceregress.yaml`, in your project:

```yaml
version: 1
driver: livekit                # or pipecat
target: my_agent.replay:build
rules:
  - rule: argument_said        # a number given to a tool that the caller never said
                                #   (from_tools: true also accepts one a tool's result gave)
    tool: confirm_order
    argument: delivery_minutes
    unit: minutes              # "half an hour" counts as 30
  - rule: required_first       # a tool was called too early
    name: contact-first        # optional: tells two rules of one kind apart
    tool: confirm_order
    said: ['address is', 'number is']   # what the agent must have said
    tools: [set_fees]                   # what must have succeeded
  - rule: never_say
    pattern: 'as an ai'
  - rule: asked_again          # a question the caller had already answered
    question: 'delivery fee[^.?!]*\?'
    answer: 'delivery fee is \d'        # or answered_by: set_fees
  - rule: tool_refused         # your code refused a call of the tool (its test needs tool_checks)
    tool: confirm_order
    raised: false              # true: a call whose tool raised counts too (LiveKit tools refuse with ToolError)
tool_checks:                   # your own check of a tool's call, run on the model's arguments
  confirm_order: my_agent.checks:confirm_order
```

Patterns are Python regular expressions. Capitals, line breaks and curly quotes make no difference.

`target` is a function that builds your agent:

```python
def build(agent_inputs: dict, started_at: datetime) -> livekit.agents.Agent:
    return Agent(instructions=..., tools=[...], llm=...)
```

On Pipecat, `target` returns `ReplayAgent(llm=..., context=...)`: a new model service and the `LLMContext` a call
starts with ([guide](docs/new-agent.md)).

A replay asks the agent's model for its next step, records the tool calls it asks for, and stops. **Your tools are
never run**, so no test can place a real order.

So a test judges what the model asks for, not what your code then does with it. Where your tool refuses some calls
(a time outside opening hours, an item not on the list), name a check that decides the same way, with no side effect:

```python
def confirm_order(arguments: dict, agent_inputs: dict) -> str | None:
    """None if the agent's code takes the call; else why it would refuse it."""
    return None if arguments.get("delivery_minutes", 0) >= 30 else "too soon"
```

`tool_refused` finds a call your code refused on a recorded call: its result was a refusal (`"ok": false` or
`"success": false` in a JSON result, not an error), or with `raised: true` also an error the tool raised. Its test,
`tool_accepted`, keeps the refused arguments and passes when every call of the tool the replayed model makes is one
your check takes. A reply with no call of the tool passes too, as telling the caller often is right; but so does one
that only claims it was done ("booked for 45 minutes"): when the refusal was the model's own mistake, set
`called: true`, or add a `not_said` check. `verify`
and `approve` run the check on the recorded step: it must refuse the stored arguments and a call there, or the test
is not approved; `run` checks again that it still refuses the stored arguments before asking the model. A test whose
check is not named, a check that raises or exits, or one that no longer refuses the call it was approved on, cannot
run. A check is given copies of the arguments and of the call's inputs, after redaction: a name the caller gave is a
label such as `[name-A]` there ([ADR-13](docs/decisions/ADR-13-tool-checks.md)).

When the failure came after one of the agent's tool calls returned, in the same reply, the test also keeps what the
agent had already done (`already_done`: its words, tool calls and their recorded results) and judges the step after
them ([ADR-09](docs/decisions/ADR-09-later-step.md)). A message your agent's own code added during the call (a nudge
after an empty turn, a note when the caller goes quiet) is kept as a `note` and replayed in its role; Gemini 3's
thought signatures are kept with their steps and sent back, since without them the model is in another state and an
earlier decision may not come back ([ADR-10](docs/decisions/ADR-10-notes.md)). Such a test needs voiceregress 0.2 or later: 0.1.0 does not
know `already_done`, and would replay the first step instead. From 0.2, a test with a field the release does not know
is neither approved nor run.

A test expects one or more of `argument_said`, `tool_called` (with some of its arguments), `tool_not_called`,
`tool_accepted` and `not_said`.

## Recording calls

Start the recorder right after `session.start(...)` and before the agent says anything, in your entrypoint:

```python
from voiceregress.adapters.livekit.recorder import record

await session.start(agent=..., room=ctx.room, record=False)
await record(ctx, session, Path("recordings"), agent_name="my-agent", agent_inputs={...}, agent_version="1.4.0")
```

Each call gets its own folder: the conversation as the model saw it (also tool calls the caller cut off), written as
it happens; the audio, the caller on the left channel and the agent on the right; what the agent was started with; and
LiveKit's session report when the call ends. `voiceregress import recordings/<folder>` reads it. The recorder needs
the `livekit` extra; importing a folder does not.

- **Nothing is sent anywhere.** LiveKit's own recording also uploads the audio to LiveKit Cloud, and may be on by
  your project's setting: `record=False` turns it off.
- **The recorder never breaks a call.** An error is logged and written into the folder, and `import` lists the record
  as incomplete. If the process stops mid-call, what was said up to then is on disk.
- A session with no audio input or output is recorded without audio.
- **What a record lacks is said.** `import` lists, as known gaps, a line of the folder it could not read, a tool
  result with no call, a change of the agent's instructions or tools during the call, audio that is missing, and
  agent inputs that had to be written as text.
- A folder holds the call as it happened, with real numbers and voices. Keep `recordings/` out of git: redaction
  happens on `import`.

On Pipecat, add the recorder as an observer; it sees every frame without being in the pipeline:

```python
from voiceregress.adapters.pipecat.recorder import CallRecorder

task = PipelineTask(pipeline, observers=[CallRecorder(Path("recordings"), agent_name="my-agent", agent_inputs={...})])
```

It writes the same kind of folder (the model's context as it grows, and the caller's audio), so `import` reads both.

`import` and `check` say how a call can be replayed: `transcript` needs the caller's lines, `audio` needs the caller's
audio (and so does `audio_then_agent`, below).

## Timing and interruptions

```console
voiceregress show 20261230-060933
```

`show` lists a stored call's events with when each was spoken, how long after the caller stopped the agent began, and
where the agent was cut off and how far into its turn the caller began. `check` adds one line: the replies measured, the
slowest, and the turns cut off. Recordings made with the LiveKit recorder have the times (from LiveKit's session report;
with a realtime model the caller's turns have only a start, so its replies are not measured), and so do those made with
the Pipecat recorder from 0.18 (from Pipecat's speaking frames: the caller's from its voice detection when the pipeline
has it, else from its turns, which end a little after the speech; the agent's from its output). Other records are shown
without times.

On Pipecat, words your code says outside the model's context (`TTSSpeakFrame(..., append_to_context=False)`, also sent
straight to the TTS service: a greeting, a filler while a tool runs) are not the next reply's: from 0.24 the recorder
follows what the output transport plays, in the order it plays it, and gives such a stretch of speech to the code's
words, kept on the call (`code_speech`) apart from the conversation a replay gives the model. A filler queued behind the
model's words, or one the TTS never voiced, takes no reply's speech; one the caller cut into keeps the words the TTS
made for it, marked cut; a sound your code plays after them (audio with no TTS context) is the agent's speech, as
before. A barge-in draft counts them as the agent speaking, also as its first speech. It needs a TTS service that marks
its contexts (`TTSStartedFrame`, as Pipecat's own do) and an output transport built on Pipecat's `BaseOutputTransport`,
with nothing that delays the audio between them (a video avatar service may); otherwise they count as the next reply's,
as before.

On a LiveKit agent, call `voiceregress.adapters.livekit.recorder.warm_up(proc)` in your worker's prewarm or setup
function (`prewarm_fnc`, or `AgentServer(setup_fnc=...)`), before it loads anything else; pass `warm_up` itself only if
you have none. LiveKit's resampler sets up a shared table on first use with no lock, and two audio streams starting
together as a call begins can abort the process ([research](specs/025-show-timing/research.md)). `record` calls it too,
but only after the session has started, which can be too late.

## Audio tests: when the agent misheard

A transcript test starts from the words that were heard, so it cannot catch a mishearing. An audio test can: it plays
the caller's own audio into your agent's recogniser and checks what it hears. It never runs the rest of the agent.

```console
voiceregress draft-audio 20261218-154424 16 --said "Yeah, the chicken tikka was for 600 rupees." --heard tikka
voiceregress approve voice-tests/20261218-154424-16-heard.yaml --by "Your name" --listened
```

`draft-audio` cuts the line from the call's audio (from the event before it to the moment it was heard; `--from-ms`
and `--to-ms` change that) into `voice-tests/clips/`, and writes the test beside it. `--said` is what the caller really
said; `--heard` is a pattern that must be heard, `--number` a number. It checks the draft at once against what the call
heard, at no cost. For a call whose record has no audio, name the file: `--audio call.wav --audio-at-ms 0`.

Listen to the clip before you approve: only a person who heard it can say what was said, so `approve` needs
`--listened`. A clip is the caller's voice: keep it out of public repositories.

Name the function that builds your recogniser, as your calls use it:

```yaml
recogniser: my_agent.replay:build_stt   # (agent_inputs, started_at) -> livekit.agents.stt.STT,
                                        #   or with driver: pipecat a Pipecat STTService
```

`run` reports transcript and audio tests apart, each with its own count. A recogniser that fails, or does not answer
within the time limit (`timeout`, counted from the end of the clip), is "could not run", not a failed test. Audio
replays run one at a time, `--interval` seconds after the last one ended: each holds a recogniser connection, and
providers limit how many are open at once (LiveKit's free plan: 5, shared with your live calls).

On LiveKit the clip plays at the speed it was spoken, as on a call, so an audio test takes as long as its clip plus
the recogniser's answer. LiveKit's gateway client stops listening 3 s after the last final transcript once the audio
has ended: a clip pushed in at once lost the later lines of recognisers that transcribe at the speed of speech
(AssemblyAI and Cartesia, in every run measured; Deepgram answers faster and lost nothing).

Measured on a real call: Deepgram heard "chicken tikka" as "chicken pickup" on the call, and again in 10 of 10 replays
with the call's settings and with today's; local Whisper heard it right 10 of 10. With only the gateway's model
changed (AssemblyAI `u3-rt-pro` or Speechmatics `enhanced`), the same test passed 10 of 10: the replay tells a fix from
the call's settings ([research](specs/004-audio-replay/research.md)).

## Words said over the agent

```console
voiceregress draft-audio 20261230-060933 2 --said "Hello, Bundu Khan, how can I help you?" --heard "b[ua]ndu" --over-agent
```

A caller who talks while the agent is still speaking can lose words that the recogniser alone would hear. On LiveKit,
the session drops the caller's audio during the agent's first seconds of speech in a session (its echo-cancellation
warm-up, 3 s by default) and during speech that cannot be interrupted. A barge-in test (`--over-agent`) plays the
caller's audio into your agent's own session at the speed of speech, while the agent speaks (silence of the recorded
length) when it spoke on the call, and checks what the session heard. The warm-up runs from the agent's first speech in
the call, so the replay starts its clock as long before the clip as that was, and the session is as the call's was. Name
the function that builds the session your calls use, with its recogniser, voice detection, turn handling and warm-up
setting:

```yaml
session: my_agent.replay:build_session   # (agent_inputs, started_at) -> livekit.agents.AgentSession
```

The replay never calls the session's model or speaks its voice, and uses the session's own settings, not your Agent's
(turn detection set on the Agent is not replayed). It needs the speaking times of a LiveKit recording imported by 0.16
or later, or a Pipecat recording made by 0.18 or later; the clip runs from just before the agent's turns that overlap
the line to just after it, and the agent speaks for as long as it did, also past the clip's end. A run ends once the
caller has stopped and nothing more is heard; words dropped entirely are heard as nothing, a failure, and so is a
recogniser that never gives a final transcript (an audio test of the same clip tells them apart). Give the session voice
detection, or `turn_detection="stt"`, so that it knows when the caller speaks. On a scripted call, the caller's first
words over the agent's opening were lost on the call and in 2 of 2 replays, and kept when the replay was told the
warm-up was over; a later barge-in was heard in full, on the call and in replay
([research](specs/026-barge-in/research.md)).

On Pipecat, the words are lost in the user aggregator: its mute strategies (`user_mute_strategies`) drop the caller's
audio and transcripts while they mute (while the agent speaks, during or until the end of its first speech), though the
recogniser in front of it hears them. There, `session:` names a function returning the call's processors from the
recogniser to the user aggregator, built as the call built them:

```python
def build_session(agent_inputs, started_at):  # -> list of Pipecat processors, the user aggregator last
    pair = LLMContextAggregatorPair(LLMContext(), user_params=my_user_params())  # VAD, turn and mute settings
    return [my_stt(), pair.user()]
```

The replay plays the clip through them while the agent sends back the speaking frames Pipecat's output transport sends
(and speaks a moment first if it had spoken before the clip), and judges the caller's messages the aggregator wrote. On
a 3.9 s spoken line with Whisper, a mute while the agent spoke over its first 1.5 s left "like to book a cleaning on
Friday morning.", a mute until the agent's first speech ended lost the whole line when that speech was in the clip and
nothing when it came before, and the recogniser alone heard the whole line every time
([research](specs/029-pipecat-barge-in/research.md)). The agent's tool calls are replayed too, when they ran on the
call, so a mute during them (`FunctionCallUserMuteStrategy`) drops the caller's words as it did: the Pipecat recorder
notes when each tool ran from 0.22 (a tool still running when the call ended is not replayed; a cancel is, as it
happened, also one the caller's own words caused). The Pipecat recorder keeps one
stretch of speech per agent turn, so a pause inside a turn is replayed as speech: a mute while the
agent speaks holds through it, and the agent's first speech ends only at its turn's end.

## Following a mishearing into the agent's decision

An audio test stops at the recogniser. `--then` follows the line into what the agent did next:

```console
voiceregress draft-audio 20261218-154424 16 --said "Yeah, the chicken tikka was for 600 rupees." --then
voiceregress approve voice-tests/20261218-154424-16-then.yaml --by "Your name" --listened
```

`argument_said` rules check the numbers the agent used against the line as the caller said it (`--said`), so an agent
that did exactly what it misheard is found too; the other rules check the call as it went, so asking again after a
mishearing is no problem. What they find in the agent's first step after the line becomes the test's checks. The line
must be the caller's last before the agent answered.

The test, in mode `audio_then_agent`, plays the clip into your recogniser, gives what it heard to your agent as the
caller's line, after the conversation before it, and judges the agent's first step against what the caller really said:
an agent that confirms a price it misheard fails, one that asks again passes. Add `--heard` or `--number` to judge the
hearing as well; a reason about the agent's step starts with what was heard. It needs both `target` and `recogniser`.

If the recogniser hears nothing, the test fails and the agent is not run; if the recogniser or the agent cannot run, the
test could not run, and the message says which. `verify` judges the line as the call heard it and the agent's reply on
the call, and the agent's step must fail there: a test that only misheard is an audio test. These tests run one at a
time, like audio tests, and `run` reports them in their own group.

## Personal data

`import` replaces phone numbers with `[phone-A]`, `[phone-B]` and so on before anything is stored, also when they were
read out digit by digit or in words, and in the digits of any script ("०३०० १२३४५६७", "๐๓๐๐ ๑๒๓๔๕๖๗"). Add your own patterns for the rest:

```yaml
redact:
  patterns:
    address: ['House \d+[^.?!]*Islamabad']
```

The same text always gets the same label. Write rules so that they match the label too (`'\[address-|House 12'`).
`phones: false` turns the phone numbers off.

What the agent passed to its tools under a person's argument names is replaced wherever it stands in the call: in the
caller's and the agent's lines, the arguments and the results. With `book(customer_name="Sara Malik", ...)`, "Sara
Malik", "sara malik" and, for a name, "Sara" or "Malik" alone all become `[name-A]` (not inside a longer word, and not
a title or particle such as "Dr" or "de" alone). Punctuation between a value's words may differ ("12 Baker Street,
London" and "12 Baker Street London"). The usual argument names are `customer_name`, `caller_name`, `full_name`,
`first_name`, `last_name` and `contact_name` (kind `name`), `address`, `street_address` and `home_address`
(`address`), and `email` and `email_address` (`email`), at any depth of the arguments; a value that says none was
given ("unknown", "guest", "n/a") is left. Add your own; `default_arguments: false` leaves the usual ones out:

```yaml
redact:
  arguments:
    name: [guest]                # a name's words alone are replaced too, in kind name only
    account: [account_holder]
```

A test drafted from such a call gives the model the label where the caller said the name, and judges it on the label
in the tool call.

Name your country, and numbers are cut where its numbering plan (Google's libphonenumber, offline) says they end:

```yaml
redact:
  region: PK
```

The numbering plan only adds to what the patterns above replace; it never gives anything back. Two numbers in a row
become `[phone-A] [phone-B]` instead of leaving the end of the second, and a number the patterns miss is seen when it
is written as its country writes it (`Call 415 555 0132.` with `US`), also with its country code (`1 415 555 0132`)
and with other digits next to it, which stay (`table 12 [phone-A]`, `[phone-A] 2 pizzas`). Out of a longer run of
digits it takes only a number grouped as its country groups it, or written as one block, so a list of amounts
stays. A number written without its leading 0 ("98765 43210" or "9876543210" in `IN`, "3001234567" in `PK`) is seen
when no other figures stand next to it, has at least 8 digits, and is grouped as with its country code or written as
one block of 10 or more; so is anything that is, digit for digit, such a number: a 10-digit id or a pair of numbers
("order 9876543210", "91031 24618" in `IN`), an amount with spaces between thousands ("54 827 836" in some
countries), or a few short codes. Decimals, times and dates are not. Without a region only numbers written with `+` or `00` in front are checked this way. The warning about a call
id that holds a phone number uses the region too.

With a region, one number keeps one label however it is written: in `FR`, "06 12 34 56 78", "+33 6 12 34 56 78",
"0033 6 12 34 56 78" and "+33 (0)6 12 34 56 78" are all `[phone-A]`, so a rule can see that the agent read back the
caller's number. Without one, a number with fewer than ten digits after its country code can get one label written
at home and another written with the code. Labels are only ever joined, never split, compared with earlier versions,
but for one case: a number followed by a time no longer shares the label of another number that only matched it with
the time's first digits. A call imported again can get other letters, and calls already stored keep theirs.

A model's thought signatures (ADR-10) are kept as they came: they are opaque state, encrypted by the provider, and a
pattern would break them. `from_tools: true` on `argument_said` counts a number from a tool's result or from a note of
your agent's code.

It is a net with holes. A number split over two lines, an address the recogniser misheard, a name the agent never
passed to a tool or one heard differently from what the tool got ("Sarah" for "Sara"), and the audio itself are not
caught; nor are a name spelled out ("S-A-R-A"), an email said aloud ("sara at example dot com"), a name written
without its accents ("Jose" for "José"), or a name only a tool's result or the agent's instructions hold. A word of a
name that is also a common word ("Will", "May") is replaced wherever it stands, and so is anything a person's argument
was given that is not a person. A pattern of yours that takes part of a value by the words around it ("(?<=my name is
)sara") can leave a person two labels, or the rest of an address in the text. A value of only titles ("Dr") is left; one
of a particle that is also a name ("Le", "Van") is replaced wherever it stands ("the [name-A] will be there"), as is a
value of only "the", "a", "an", "my", "our" or "your" ("My"), but such a word of a longer name is replaced alone only
after a title ("Ms Le"). A value with a label in it (an address ending in a phone number) takes any label of that kind
where two or more of its other words are, so two emails at one domain with a number before the @, or two addresses that
differ only in their number, can share a label. Label letters follow the order of the values the agent gave its tools,
then of the call.
Nor is a phone number a tool was given as a plain number (`3001234567`): changing its type would change what a test
compares. Without a `region`, two phone numbers right next to each other can leave the end of the second in the text
("0300 1234567 0301 7654321" gives "[phone-A] 7654321"), and some writings are not seen at all ("415 555 0132"). With
one, a number the patterns miss, grouped oddly and with other digits next to it ("table 12 4155 55 0132"), is still
left. With or without one, a short number right after a phone number can go with it ("0300 0000001 150 rupees" gives
"[phone-A] rupees"); a clock time or an ISO date after it, set apart by a space or ". ", stays
("[phone-A] 22:00") when the digits before it are a whole number: a valid one of the region, or without a region at
least ten digits. Digits inside a UUID (`729e9f94-099b-4703-8ca7-7bc37f49b098`) are kept, and a number written
right after one is still replaced. A list of times or prices, or a string of ten spoken digits,
can be taken for a phone number, and a short list that is exactly one valid number of the country ("77 02 04 98 06"
in `US`, "163 141 917" in `IT`) is: a doubt is replaced. Two different numbers share a label when their last ten
digits are the same, as written or with their country codes ("06 12 34 56 78" and "+39 06 1234 5678"); then every
writing of either number in that call has it. `import` prints what it replaced: read it, and read a call
before you publish a test made from it.

## What it does not do yet

- Time the code's words outside the context with a TTS service that does not mark its contexts, or an output
  transport not built on Pipecat's: they are counted as part of the next reply.
- Replay a whole call's timing. A barge-in test replays one caller line into the session while the agent speaks; how
  long the agent takes to answer is shown, not tested.
- Record calls from frameworks other than LiveKit and Pipecat. You export those yourself.
- Replay a later step of a reply recorded on Pipecat before 0.19 (except the step after a note of the agent's code), or
  with a model that answers without new requests (a realtime one, or one whose service talks to it directly, such as
  OpenAI Live or Soniox, which also announce parallel calls one by one; a failover that asks again counts too): the
  record then says so and keeps the old rule. Pipecat's context keeps a reply's parallel tool calls as separate
  messages and its words after them; from 0.19 the recorder writes, with each step, the request to the model at which
  it first was in the context, and `draft` uses that to tell which answer of the model each step was. Words the
  agent's own code spoke (`TTSSpeakFrame`) take no number, so a later step of their reply keeps the old rule; but if
  they open a reply, or follow a note, they are still taken for the model's step (as on LiveKit). With interruptions
  turned off, a caller's line said while the model was still answering can make that answer's call look like the
  answer to the caller's line.
- Run the agent's tools themselves: a test checks a call with your own pure check of it (`tool_checks`), which you
  keep in step with the tool.
- Find names or addresses the agent never passed to a tool and no pattern of yours matches.

Not every recorded failure can be replayed. Repeat a new test against the unfixed agent before you trust it: the first
call tried here never failed again, because its record was incomplete
([research](specs/001-first-failure/research.md)).

## Development

```console
uv sync --all-extras
uv run pytest && uv run mypy && uv run ruff check . && uv run ruff format --check .
```

Decisions are in [docs/decisions](docs/decisions).

## License

MIT: see [LICENSE](LICENSE).
