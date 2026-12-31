"""Milestone 33: speech of the agent's code that never enters the model's context (a filler said with
TTSSpeakFrame(..., append_to_context=False)) is the call's own, not part of the next reply."""

import itertools
import json

import pytest

from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord, TurnEvent

RATE = 16000
SYSTEM = {"role": "system", "content": "You book appointments."}


async def pipeline_call(tmp_path, mode, greeting=None):
    """A real Pipecat pipeline: its aggregators, a real TTS service base and output transport (audio played at the speed
    of speech), the model faked. ``mode``: what the model and the code say."""
    import asyncio
    import math
    import struct

    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        EndFrame,
        LLMContextFrame,
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        LLMTextFrame,
        OutputAudioRawFrame,
        SpeechOutputAudioRawFrame,
        TranscriptionFrame,
        TTSAudioRawFrame,
        TTSSpeakFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
    from pipecat.processors.filters.identity_filter import IdentityFilter
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.services.tts_service import TTSService
    from pipecat.transports.base_output import BaseOutputTransport
    from pipecat.transports.base_transport import TransportParams
    from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
    from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
    from pipecat.turns.user_turn_strategies import UserTurnStrategies

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    class Model(FrameProcessor):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if not isinstance(frame, LLMContextFrame) or direction != FrameDirection.DOWNSTREAM:
                await self.push_frame(frame, direction)
                return
            if frame.speculation or frame.context.get_messages()[-1].get("role") != "user":
                return
            await asyncio.sleep(0.1)
            if mode == "text_then_filler":  # the model speaks and calls a tool; the code says a filler meanwhile
                await self.push_frame(LLMFullResponseStartFrame())
                await self.push_frame(LLMTextFrame("Let me look."))
                await self.push_frame(LLMFullResponseEndFrame())
            # a long filler; the caller speaks again while it plays
            if mode == "cut_filler" and frame.context.get_messages()[-1].get("content") == "A cleaning on Friday.":
                await self.push_frame(TTSSpeakFrame("One moment please while I look.", append_to_context=False))
                return
            if mode == "chime":  # a filler, then a sound the code plays (audio with no TTS context), then the reply
                await self.push_frame(TTSSpeakFrame("One moment.", append_to_context=False))
                await asyncio.sleep(1.0)
                tone = b"".join(struct.pack("<h", int(8000 * math.sin(i / 5))) for i in range(int(RATE * 0.6)))
                for i in range(0, len(tone), RATE // 50 * 2):
                    await self.push_frame(SpeechOutputAudioRawFrame(tone[i : i + RATE // 50 * 2], RATE, 1))
                await asyncio.sleep(0.2)
            if mode in ("text_then_filler", "filler", "silent_filler", "two_fillers"):
                await self.push_frame(TTSSpeakFrame("One moment.", append_to_context=False))
                if mode == "two_fillers":
                    await self.push_frame(TTSSpeakFrame("Still looking.", append_to_context=False))
                await asyncio.sleep(1.5)  # a tool runs
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(LLMTextFrame("Booked for Friday."))
            await self.push_frame(LLMFullResponseEndFrame())
            if mode == "after_reply":  # the code adds a line after the reply, outside the context
                await self.push_frame(TTSSpeakFrame("Anything else?", append_to_context=False))

    class Voice(TTSService):
        def __init__(self, **kw):
            super().__init__(push_start_frame=True, push_stop_frames=True, sample_rate=RATE, **kw)

        def can_generate_metrics(self):
            return False

        async def run_tts(self, text, context_id):
            if mode == "silent_filler" and "moment" in text.lower():
                return  # the TTS gave no audio for it
            secs = 2.0 if "while i look" in text.lower() else 0.3 if "moment" in text.lower() else 0.8
            audio = b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(int(RATE * secs)))
            for i in range(0, len(audio), RATE // 50 * 2):
                yield TTSAudioRawFrame(audio[i : i + RATE // 50 * 2], RATE, 1, context_id=context_id)

    class Output(BaseOutputTransport):
        async def start(self, frame):
            await super().start(frame)
            await self.set_transport_ready(frame)

        async def write_frame(self, frame):
            if isinstance(frame, OutputAudioRawFrame):
                await asyncio.sleep(len(frame.audio) / 2 / RATE)
            return True

        async def write_audio_frame(self, frame):  # Pipecat 1.17's name
            await asyncio.sleep(len(frame.audio) / 2 / RATE)
            return True

    rec = CallRecorder(tmp_path, agent_name="clinic")
    turns = UserTurnStrategies(
        start=[VADUserTurnStartStrategy()], stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.2)]
    )
    pair = LLMContextAggregatorPair(
        LLMContext(messages=[SYSTEM]), user_params=LLMUserAggregatorParams(user_turn_strategies=turns)
    )
    voice = Voice()
    output = Output(TransportParams(audio_out_enabled=True, audio_out_sample_rate=RATE))
    task = PipelineTask(
        # a processor between the TTS and the output transport (an audio filter): it passes frames on as they are made
        Pipeline([pair.user(), Model(), voice, IdentityFilter(), output, pair.assistant()]),
        params=PipelineParams(),
        observers=[rec],
    )

    async def caller():
        await asyncio.sleep(0.3)
        if greeting == "task":
            await task.queue_frames([TTSSpeakFrame("Hello, North Clinic.", append_to_context=False)])
            await asyncio.sleep(1.5)
        elif greeting == "tts_queue":  # straight to the TTS service, as Pipecat's examples do from an event handler
            await voice.queue_frame(TTSSpeakFrame("Hello, North Clinic.", append_to_context=False))
            await asyncio.sleep(1.5)
        lines = ["A cleaning on Friday.", "Yes please."] if mode == "cut_filler" else ["A cleaning on Friday."]
        for n, words in enumerate(lines):
            await task.queue_frames([VADUserStartedSpeakingFrame()])
            await asyncio.sleep(0.8)
            await task.queue_frames([TranscriptionFrame(words, "u", "now"), VADUserStoppedSpeakingFrame()])
            await asyncio.sleep(1.0 if mode == "cut_filler" and n == 0 else 5.0)  # into the filler
        await task.queue_frames([EndFrame()])

    await asyncio.wait_for(asyncio.gather(PipelineRunner(handle_sigint=False).run(task), caller()), 60)
    call = RecordingSource().load(rec.folder)
    agent = [
        (e.text, e.spoke_from_ms, e.spoke_to_ms)
        for e in call.events
        if isinstance(e, TurnEvent) and e.speaker == "agent"
    ]
    code = [(s.text, s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech]
    cut = [s.interrupted for s in call.code_speech]
    return agent, code, cut


EXPECTED = {
    # mode, greeting: the agent's turns and the code's speech, in the order they were spoken
    ("text_then_filler", None): (["Let me look.", "Booked for Friday."], ["One moment."]),
    ("filler", None): (["Booked for Friday."], ["One moment."]),
    ("silent_filler", None): (["Booked for Friday."], []),  # never played: it takes no one's speech
    ("two_fillers", None): (["Booked for Friday."], ["One moment.", "Still looking."]),
    ("after_reply", None): (["Booked for Friday."], ["Anything else?"]),
    ("plain", "task"): (["Booked for Friday."], ["Hello, North Clinic."]),
    ("plain", "tts_queue"): (["Booked for Friday."], ["Hello, North Clinic."]),  # never seen as a TTSSpeakFrame
    # a sound the code played after its words: the agent's speech, as before, not the code's words
    ("chime", None): (["Booked for Friday."], ["One moment."]),
    # cut while it played: its words as the TTS made them (they pass the transport only at the audio's end)
    ("cut_filler", None): (["Booked for Friday."], ["One moment please while I look."]),
}


@pytest.mark.parametrize(("mode", "greeting"), list(EXPECTED))
async def test_each_stretch_of_speech_is_its_speakers_on_a_real_pipeline(tmp_path, mode, greeting):
    """What the output transport played says whose each stretch was: a filler queued behind the model's words, one the
    TTS never voiced, or one sent straight to the TTS service takes no reply's speech."""
    agent, code, cut = await pipeline_call(tmp_path, mode, greeting)
    assert cut == ([True] if mode == "cut_filler" else [None] * len(code)), cut
    turns, said = EXPECTED[(mode, greeting)]
    assert [a[0] for a in agent] == turns and [c[0] for c in code] == said, (agent, code)
    assert all(a[1] is not None and a[2] is not None for a in agent), agent  # every reply has its own times
    spans = sorted([(a[1], a[2]) for a in agent] + [(c[1], c[2]) for c in code])
    assert all(b <= c for (_, b), (c, _) in itertools.pairwise(spans)), spans  # none overlaps another
    if mode == "text_then_filler":
        assert agent[0][2] <= code[0][1] <= code[0][2] <= agent[1][1], (agent, code)  # in the order they were played


def test_code_speech_off_the_calls_clock_is_left_out_with_a_note(tmp_path):
    from voiceregress.adapters.folder import RecordingSource

    folder = tmp_path / "call-1"
    folder.mkdir()
    (folder / "recording.json").write_text(
        json.dumps(
            {"recorder": "voiceregress 1", "framework": "pipecat", "call_id": "call-1", "agent_name": "a",
             "agent_inputs": {}, "started_at": 1000.0, "audio_started_at": None, "finished": True, "errors": []}
        ),
        encoding="utf-8",
    )  # fmt: skip
    items = [
        {"id": "item_1", "type": "message", "created_at": 1000.1, "role": "user", "content": ["Book Friday."]},
        {"id": "item_2", "type": "code_speech", "created_at": 1000.2, "text": "Hold on.", "started_at": 1000.2,
         "stopped_at": 1000.9},
        {"id": "item_3", "type": "code_speech", "created_at": 1000.3, "text": "Far.", "started_at": 9.0e9,
         "stopped_at": 9.0e9},
    ]  # fmt: skip
    (folder / "events.jsonl").write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
    call = RecordingSource().load(folder)
    assert [(s.text, s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech] == [("Hold on.", 200, 900)]
    assert any("code's speech" in gap for gap in call.gaps), call.gaps
    assert not any("could not be read" in gap for gap in call.gaps), call.gaps


def test_a_barge_in_draft_counts_the_codes_speech_as_the_agents(call_data):
    from voiceregress.regression.draft import barge_in_window

    for event in call_data["events"]:
        if event["seq"] == 5:
            event["spoke_from_ms"], event["spoke_to_ms"] = 800, 1500
    call_data["code_speech"] = [{"text": "One moment.", "spoke_from_ms": 600, "spoke_to_ms": 1000}]
    start, _, spans, _ = barge_in_window(parse(CallRecord, call_data), 5)
    assert (start, [(s.from_ms, s.to_ms) for s in spans]) == (300, [(300, 700)])


def test_a_greeting_the_code_said_is_the_agents_first_speech(call_data):
    from voiceregress.regression.draft import barge_in_window

    for event in call_data["events"]:
        if event["seq"] == 1:
            event["spoke_from_ms"], event["spoke_to_ms"] = 5000, 6000
        if event["seq"] == 5:
            event["spoke_from_ms"], event["spoke_to_ms"] = 5800, 6500
    call_data["code_speech"] = [{"text": "Hello, Smile Dental.", "spoke_from_ms": 100, "spoke_to_ms": 1500}]
    start, _, _, before = barge_in_window(parse(CallRecord, call_data), 5)
    assert before == start - 100


async def test_only_what_the_output_transport_plays_says_whose_speech_it_is(tmp_path):
    """A processor before the transport passes a TTS context on when it is made, not when it is played."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TTSStartedFrame
    from pipecat.observers.base_observer import FramePushed
    from pipecat.processors.filters.identity_filter import IdentityFilter
    from pipecat.processors.frame_processor import FrameDirection
    from pipecat.transports.base_output import BaseOutputTransport
    from pipecat.transports.base_transport import TransportParams

    from voiceregress.adapters.pipecat.recorder import CallRecorder

    rec = CallRecorder(tmp_path, agent_name="a")
    code = TTSStartedFrame(append_to_context=False)
    await rec.on_push_frame(FramePushed(IdentityFilter(), None, code, FrameDirection.DOWNSTREAM, 0, first_push=False))
    assert rec._code_playing is False
    transport = BaseOutputTransport(TransportParams())
    await rec.on_push_frame(FramePushed(transport, None, code, FrameDirection.DOWNSTREAM, 0, first_push=False))
    assert rec._code_playing is True
    await rec.on_push_frame(FramePushed(transport, None, code, FrameDirection.UPSTREAM, 0, first_push=False))
    await rec.on_push_frame(
        FramePushed(
            transport, None, TTSStartedFrame(append_to_context=True), FrameDirection.UPSTREAM, 0, first_push=False
        )
    )
    assert rec._code_playing is True  # an upstream copy is no playing
    await rec.cleanup()


async def played(tmp_path, steps):
    """``steps``: (time, frame, pushed by the output transport as it plays); a list of messages is a context write."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.observers.base_observer import FramePushed
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.frame_processor import FrameDirection
    from pipecat.transports.base_output import BaseOutputTransport
    from pipecat.transports.base_transport import TransportParams

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    now = [1000.0]
    rec = CallRecorder(tmp_path, agent_name="a", _clock=lambda: now[0])
    transport, context = BaseOutputTransport(TransportParams()), LLMContext(messages=[])
    for at, step, by_transport in steps:
        now[0] = at
        if isinstance(step, list):
            context.set_messages(step)
            step = LLMContextFrame(context=context)
        source = transport if by_transport else None
        await rec.on_push_frame(
            FramePushed(source, None, step, FrameDirection.DOWNSTREAM, 0, first_push=not by_transport)
        )
    await rec.cleanup()
    call = RecordingSource().load(rec.folder)
    agent = [(e.spoke_from_ms, e.spoke_to_ms) for e in call.events if isinstance(e, TurnEvent) and e.speaker == "agent"]
    return agent, [(s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech]


ASK = {"role": "user", "content": "Book Friday."}
REPLY = {"role": "assistant", "content": "Booked."}


async def test_the_reply_beginning_while_the_codes_words_play_splits_the_stretch(tmp_path):
    """A TTS that does not end each context: the reply's context starts within one stretch of speech."""
    from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TTSStartedFrame

    agent, code = await played(
        tmp_path,
        [
            (1000.0, [ASK], False),
            (1000.5, TTSStartedFrame(append_to_context=False), True),
            (1000.5, BotStartedSpeakingFrame(), False),
            (1001.5, TTSStartedFrame(append_to_context=True), True),
            (1003.0, BotStoppedSpeakingFrame(), False),
            (1003.5, [ASK, REPLY], False),
        ],
    )
    assert (agent, code) == ([(1500, 3000)], [(500, 1500)])


async def test_after_an_interruption_what_plays_next_is_not_the_codes_words(tmp_path):
    """The code's context was dropped by the caller's cut, with no end of it played; the next sound is the agent's."""
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
        InterruptionFrame,
        TTSStartedFrame,
    )

    agent, code = await played(
        tmp_path,
        [
            (1000.0, [ASK], False),
            (1000.5, TTSStartedFrame(append_to_context=False), True),
            (1000.6, InterruptionFrame(), False),
            (1002.0, BotStartedSpeakingFrame(), False),  # a sound the code plays, with no TTS context
            (1003.0, BotStoppedSpeakingFrame(), False),
            (1003.5, [ASK, REPLY], False),
        ],
    )
    assert (agent, code) == ([(2000, 3000)], [])
