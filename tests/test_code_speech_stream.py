"""Milestone 33, final check: speech-stream audio (an avatar), where TTSStoppedFrame does not stop the bot, and the
transport stops it only after a silence: the wait after a filler is no one's speech; the filler ends where it did."""

import pytest

pytest.importorskip("pipecat")
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    LLMContextFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.observers.base_observer import FramePushed
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams

from voiceregress.adapters.folder import RecordingSource
from voiceregress.adapters.pipecat.recorder import CallRecorder

DOWN = FrameDirection.DOWNSTREAM


async def test_silence_after_a_filler_is_not_the_replys_start(tmp_path):
    now = [1000.0]
    rec = CallRecorder(tmp_path, agent_name="a", _clock=lambda: now[0])
    out = BaseOutputTransport(TransportParams())
    context = LLMContext(messages=[])

    async def at(t, frame, played=False, messages=None):
        now[0] = t
        if messages is not None:
            context.set_messages(messages)
            frame = LLMContextFrame(context=context)
        await rec.on_push_frame(FramePushed(out if played else None, None, frame, DOWN, 0, first_push=not played))

    ask = {"role": "user", "content": "Book Friday."}
    reply = {"role": "assistant", "content": "Booked."}
    code = TTSStartedFrame(context_id="f", append_to_context=False)
    words = TTSTextFrame("One moment.", aggregated_by="sentence", context_id="f")
    await at(1000.0, None, messages=[ask])
    await at(1000.5, code)  # made by the TTS
    await at(1000.5, words)
    await at(1000.6, code, played=True)
    await at(1000.6, BotStartedSpeakingFrame())
    await at(1001.0, words, played=True)
    await at(1001.0, TTSStoppedFrame(context_id="f"), played=True)  # speech-stream audio: no stop yet
    await at(1001.35, BotStoppedSpeakingFrame())  # the transport's silence timeout
    # a tool runs for 1.5 s, then the reply
    started = TTSStartedFrame(context_id="r")
    await at(1002.9, started)
    await at(1003.0, started, played=True)
    await at(1003.0, BotStartedSpeakingFrame())
    await at(1004.0, BotStoppedSpeakingFrame())
    await at(1004.1, None, messages=[ask, reply])
    await rec.cleanup()
    call = RecordingSource().load(rec.folder)
    agent = [(e.spoke_from_ms, e.spoke_to_ms) for e in call.events if e.type == "turn" and e.speaker == "agent"]
    code_speech = [(s.text, s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech]
    assert code_speech == [("One moment.", 600, 1000)], code_speech
    assert agent == [(3000, 4000)], (agent, code_speech)
