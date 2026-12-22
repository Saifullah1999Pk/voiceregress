"""Audio files other than WAV (the recorder's Ogg Opus), decoded with PyAV, which LiveKit Agents already needs."""

from __future__ import annotations

from array import array
from pathlib import Path

from voiceregress.store.audio import Audio, AudioError


def read_audio(path: Path, track: int | None = None) -> Audio:
    """One channel (``track``, default the first) of any file PyAV decodes, as 16-bit samples at its own rate."""
    import av

    channel = track or 0
    try:
        with av.open(str(path)) as container:
            stream = container.streams.audio[0]
            channels, rate = stream.codec_context.channels, stream.codec_context.sample_rate
            if not 0 <= channel < channels:
                raise AudioError(f"{Path(path).name} has {channels} channel(s): there is no track {channel}")
            resampler = av.AudioResampler(format="s16", layout=stream.codec_context.layout, rate=rate)
            data = bytearray()
            for frame in container.decode(stream):
                for out in resampler.resample(frame):
                    data += bytes(out.planes[0])[: out.samples * channels * 2]
    except AudioError:
        raise
    except (OSError, av.FFmpegError, IndexError) as exc:
        raise AudioError(f"{Path(path).name} could not be decoded: {exc}") from exc
    samples = array("h", bytes(data))
    return Audio(samples[channel::channels] if channels > 1 else samples, rate)
