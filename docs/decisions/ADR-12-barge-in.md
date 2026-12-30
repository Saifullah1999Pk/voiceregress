# ADR-12: Barge-in tests

**Status**: accepted, 2026-12-30. Adds to ADR-08 and ADR-11.

## Decision

A fourth mode, `barge_in`, still schema version 1. Its test holds a clip, the one caller line in it (what the caller
really said), `agent_speech` (when the agent spoke on the call, from the start of the clip) and only the checks `heard`
and `heard_number`. A run builds the project's session (`session:`, a LiveKit `AgentSession`), plays the clip into it at
the speed of speech while the agent speaks silence for each span, with an agent of voiceregress's that has no model,
voice or tools and never answers, and judges the session's final transcripts. A test says how long before the clip the
agent first spoke in the call (`agent_first_spoke_before_ms`): LiveKit's echo-cancellation warm-up is a clock that runs
from then, so the replay starts it (a moment of the agent speaking) as long before the clip, with the session's own
warm-up setting. The session is then as the call's was at the clip, if the session function builds it as the call's.
`verify` judges the line as heard on the call; `approve` needs `--listened`. Pipecat since Milestone 29 (below).

## Why

An audio test plays a clip into the recogniser with no agent speaking, so words a session drops while the agent
speaks pass it. LiveKit drops the caller's audio during the agent's first seconds of speech in a session (its
echo-cancellation warm-up) and during uninterruptible speech: Milestone 25's calls lost the caller's first words over
the agent's opening in 6 of 6, and the recogniser alone heard them. Replaying through the session, with the agent
speaking when it spoke and the warm-up as it was, loses them again, and only then (research). A fresh session for
each replay would otherwise drop words over any agent turn. A mode of its own, not a field
on an audio test: it needs another target and runs another path, and an older release refuses the mode (ADR-07).
The agent's words are left out: the session reacts to its speaking, and its model would answer differently each time.

The agent's first turn in a record without its speaking times counts as spoken long before the clip (the warm-up
over): a turn cut before any of its audio played would have left the warm-up to come.

## Amendment (Milestone 29): Pipecat

The same mode and test replay on Pipecat. There the words are lost in the user aggregator, whose mute strategies drop
the caller's audio and transcripts while they mute, so the replay goes through the call's own processors from the
recogniser to the user aggregator (`session:` returns them, the aggregator last). The agent sends back, at the
recorded times, the speaking frames Pipecat's output transport sends to the processors before it, and speaks a moment
first when it had spoken before the clip: Pipecat's strategies keep a state (the first speech done), not a clock, so
`agent_first_spoke_before_ms` only says whether. What was heard is the caller's messages the aggregator wrote during
the run, read before the pipeline is cancelled (a cancel writes a turn left open). Spans are spoken in order from
one clock, touching ones as one stretch, and keep their recorded length past the clip's end (on both frameworks): a
mute while the agent speaks holds until it stops, also for words a recogniser gives late. A pause inside
one recorded agent turn is replayed as speech. From Milestone 31 the tools' runs are replayed too (`tool_runs`, from
when the Pipecat recorder saw each call announced to its result or cancel): the replay announces a call at each run's
start and gives its result at its end, upstream as the model's service sends them, so a mute during tool calls is as
it was; the LiveKit replay leaves them, LiveKit having no such mute. A run ends where the call's did, also when the
caller's own interruption cancelled it: a test of a mute added since replays that cancel, though with the mute it
could not have come. A tool still running at the call's end has no result and is not replayed. Why a
pipeline of the call's processors and not the whole pipeline: the model, voice and output transport would answer and
speak differently each time, as on LiveKit. The agent's speech is kept at most 30 s past the clip, well within a run's
time limit.
