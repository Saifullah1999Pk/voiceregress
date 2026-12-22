"""The caller's audio: read a WAV file, cut a clip from it, write the clip as mono 16-bit WAV. Standard library only.

Other formats (the LiveKit recorder's Ogg) are decoded by the adapter that wrote them, into the same ``Audio``.
"""

from __future__ import annotations

import io
import sys
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path


class AudioError(ValueError):
    """The audio cannot be read or cut; the message says why."""


@dataclass(frozen=True)
class Audio:
    """Mono 16-bit samples."""

    samples: array[int]
    rate: int

    @property
    def ms(self) -> int:
        return len(self.samples) * 1000 // self.rate


def _native(samples: array[int]) -> array[int]:
    if sys.byteorder == "big":  # WAV is little-endian
        samples.byteswap()
    return samples


def read_wav(path: Path, track: int | None = None) -> Audio:
    """One channel (``track``, default the first) of a 16-bit PCM WAV file."""
    try:
        with wave.open(str(path), "rb") as file:
            channels, width, rate = file.getnchannels(), file.getsampwidth(), file.getframerate()
            data = file.readframes(file.getnframes())
    except (OSError, EOFError, wave.Error) as exc:
        raise AudioError(f"{Path(path).name} is not a WAV file this version reads: {exc}") from exc
    if width != 2:
        raise AudioError(f"{Path(path).name} has {8 * width}-bit samples; only 16-bit PCM is read")
    channel = track or 0
    if not 0 <= channel < channels:
        raise AudioError(f"{Path(path).name} has {channels} channel(s): there is no track {channel}")
    data = data[: len(data) - len(data) % (2 * channels)]  # a file cut off mid-write: its last whole frame
    samples = _native(array("h", data))
    return Audio(samples[channel::channels] if channels > 1 else samples, rate)


def cut(audio: Audio, from_ms: int, to_ms: int) -> Audio:
    """From ``from_ms`` to ``to_ms`` of the audio itself (not of the call)."""
    if not 0 <= from_ms < to_ms <= audio.ms:
        raise AudioError(f"a clip from {from_ms} to {to_ms} ms does not fit in audio of {audio.ms} ms")
    return Audio(audio.samples[from_ms * audio.rate // 1000 : to_ms * audio.rate // 1000], audio.rate)


def wav_bytes(audio: Audio) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(audio.rate)
        file.writeframes(_native(array("h", audio.samples)).tobytes())
    return out.getvalue()
