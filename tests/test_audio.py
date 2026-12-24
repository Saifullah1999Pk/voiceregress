"""Clips are cut from the caller's audio exactly, and written as plain 16-bit WAV."""

import io
import wave
from array import array

import pytest

from voiceregress.store.audio import Audio, AudioError, cut, read_wav, wav_bytes


def write_wav(path, samples, rate=16000, channels=1, width=2):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(array("h", samples).tobytes() if width == 2 else bytes(samples))
    return path


def test_a_mono_wav_is_read_as_it_is(tmp_path):
    audio = read_wav(write_wav(tmp_path / "a.wav", range(16000)))
    assert audio.rate == 16000 and audio.ms == 1000
    assert audio.samples[:3].tolist() == [0, 1, 2]


def test_one_track_of_a_stereo_wav_is_read(tmp_path):
    left_right = [v for i in range(100) for v in (i, -i)]
    assert read_wav(write_wav(tmp_path / "s.wav", left_right, channels=2), track=1).samples[:3].tolist() == [0, -1, -2]
    with pytest.raises(AudioError, match="track 2"):
        read_wav(tmp_path / "s.wav", track=2)


def test_a_clip_is_cut_to_the_sample():
    clip = cut(Audio(array("h", range(16000)), 16000), 200, 500)
    assert len(clip.samples) == 4800 and clip.samples[0] == 3200


@pytest.mark.parametrize(("start", "end"), [(-1, 500), (200, 1001), (500, 500)])
def test_a_clip_outside_the_audio_is_refused(start, end):
    with pytest.raises(AudioError, match="1000 ms"):
        cut(Audio(array("h", range(16000)), 16000), start, end)


def test_only_16_bit_wav_is_read(tmp_path):
    with pytest.raises(AudioError, match="16-bit"):
        read_wav(write_wav(tmp_path / "8.wav", [128] * 100, width=1))
    (tmp_path / "x.wav").write_bytes(b"not audio")
    with pytest.raises(AudioError, match=r"x\.wav"):
        read_wav(tmp_path / "x.wav")


def test_a_clip_is_written_as_mono_16_bit_wav():
    data = wav_bytes(Audio(array("h", [1, 2, 3]), 8000))
    with wave.open(io.BytesIO(data)) as back:
        assert (back.getnchannels(), back.getsampwidth(), back.getframerate(), back.getnframes()) == (1, 2, 8000, 3)


def test_the_recorders_ogg_is_decoded_one_track_at_a_time(tmp_path):
    av = pytest.importorskip("av")
    from voiceregress.adapters.livekit.audio_file import read_audio

    path = tmp_path / "audio.ogg"
    with av.open(str(path), "w", format="ogg") as out:
        stream = out.add_stream("libopus", rate=48000, layout="stereo")
        import numpy as np

        left = (np.sin(np.arange(48000) / 10) * 8000).astype(np.int16)
        both = np.stack([left, np.zeros_like(left)]).T.reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(both, format="s16", layout="stereo")
        frame.sample_rate = 48000
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    caller, agent = read_audio(path, 0), read_audio(path, 1)
    assert caller.rate == 48000 and 950 <= caller.ms <= 1100
    assert max(caller.samples) > 4000 > max(agent.samples)


def test_a_wav_cut_short_is_read_to_its_last_whole_sample(tmp_path):
    path = write_wav(tmp_path / "a.wav", range(100))
    path.write_bytes(path.read_bytes()[:-1])  # a recording that stopped mid-write
    assert len(read_wav(path).samples) == 99


def test_lengths_and_cuts_follow_the_audios_own_rate():
    audio = Audio(array("h", [i % 30000 for i in range(72000)]), 48000)
    assert audio.ms == 1500
    clip = cut(audio, 200, 500)
    assert len(clip.samples) == 14400 and clip.samples[0] == 9600


def test_a_stereo_wav_cut_short_keeps_its_tracks_apart(tmp_path):
    path = write_wav(tmp_path / "s.wav", [v for i in range(1, 101) for v in (i, -i)], channels=2)
    path.write_bytes(path.read_bytes()[:-2])  # half of the last frame
    left, right = read_wav(path, track=0).samples, read_wav(path, track=1).samples
    assert len(left) == len(right) == 99  # the half frame is dropped from both tracks
    assert all(v > 0 for v in left) and all(v < 0 for v in right)


def test_reading_other_audio_without_pyav_says_what_to_install(tmp_path, monkeypatch):
    import sys

    from voiceregress.cli.config import ConfigError
    from voiceregress.cli.main import _read_audio

    monkeypatch.setitem(sys.modules, "av", None)  # PyAV not installed
    with pytest.raises(ConfigError, match=r"voiceregress\[livekit\]"):
        _read_audio(tmp_path / "call.ogg", None)
