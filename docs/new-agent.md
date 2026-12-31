# Plugging in a new agent

voiceregress needs three things from your project: recorded calls, a function that builds your agent for a replay,
and rules that name your tools. The clinic example (`examples/clinic/`) does all three, on Pipecat (`clinic_agent.py`,
`call.py`) and on LiveKit (`clinic_livekit.py`, `call_livekit.py`, a text session with no room); read it beside this
guide.

## 1. Record calls

| Your agent runs on | Add | You get |
| --- | --- | --- |
| LiveKit Agents | `await record(ctx, session, Path("recordings"), agent_name=...)` right after `session.start(...)`, and `warm_up(proc)` in the worker's prewarm or setup function | a folder per call, with audio and when each turn was spoken |
| Pipecat | `PipelineTask(pipeline, observers=[CallRecorder(Path("recordings"), agent_name=...)])` | a folder per call, with the caller's audio |
| anything else | write one JSON file per call in the call format (`schemas/call-record-v1.json`) | a file per call |

Give the recorder what the agent was started with (`agent_inputs`) and a version (a git hash): a replay rebuilds the
agent from them. A recorder never breaks a call; an error is written into the folder and `import` lists it.

## 2. Build the agent for a replay

`target` in `voiceregress.yaml` names a function `(agent_inputs: dict, started_at: datetime)` that builds your agent
the way a call starts, with its real prompt, tools and model:

- **LiveKit**: return a `livekit.agents.Agent` with its own `llm`.
- **Pipecat**: return `voiceregress.adapters.pipecat.transcript.ReplayAgent(llm=..., context=...)`: a new model
  service and the `LLMContext` a call starts with (system message and tools).

A replay asks the model for its next step and records the tool calls it asks for. **Your tools never run**, so build
them as in a call; nothing behind them is reached.

For audio tests, `recogniser` names a function with the same arguments that returns the recogniser your calls use
(a LiveKit `stt.STT`, or with `driver: pipecat` a Pipecat `STTService`), without any fallback that would hide its
failures. An `audio_then_agent` test uses both: what the recogniser heard goes to the agent your `target` builds.

For barge-in tests, `session` names a function with the same arguments that returns, on LiveKit, the `AgentSession`
your calls use, with its recogniser, voice detection and turn handling (its model and voice are never used), and on
Pipecat the call's processors from the recogniser to the user aggregator (`[stt, pair.user()]`), with its voice
detection, turn and mute settings.

Where your tools refuse some calls, `tool_checks` names, per tool, a check that decides as the tool does, with no side
effect: a test can then judge a call by it (the README's "a test judges what the model asks for").

## 3. Name your tools in rules

```yaml
version: 1
driver: pipecat            # or livekit
target: clinic_agent:replay
rules:
  - rule: argument_said    # a number given to a tool that the caller never said (from_tools: true: or a tool gave)
    tool: book_appointment
    argument: time
  - rule: required_first   # a tool called before another succeeded, or before the agent said something
    tool: book_appointment
    tools: [check_availability]
```

Run `check` on a few calls that went well. A rule that finds problems in good calls is too broad: narrow it before you
trust what it finds.

## 4. From a failed call to a test

```console
voiceregress import recordings/<call>
voiceregress check <call id>
voiceregress draft <call id> <finding>
voiceregress verify voice-tests/<test>.yaml      # must fail on what the agent did on the call
voiceregress approve voice-tests/<test>.yaml --by "Your name"
voiceregress run --repeat 10 --interval 5
```

Before you trust a test, run it about ten times against the agent as it was when the call happened (a git worktree
of that commit, never the copy you are editing): a test that does not fail there tests nothing. Then fix the agent
and run it again. Models answer differently from run to run; count, do not try once.

## What the example showed

The clinic agent booked a time the caller never chose. The test failed 10 of 10 on the unfixed agent; a one-line
prompt fix passed only 2 of 10; a clearer prompt passed 10 of 10
([research](../specs/005-pipecat/research.md)). Without the counted runs, the first fix would have looked done.
