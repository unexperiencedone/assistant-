"""Microphone in and speaker out through PortAudio (sounddevice, which carries its own copy)."""

from __future__ import annotations

import re
import threading

import speech_recognition as sr


# -- the microphone ----------------------------------------------------------------------
# sounddevice, not PyAudio: it ships PortAudio inside its wheel for every Python, where
# PyAudio has no wheel past 3.13 and needs PortAudio's headers to build (it failed to
# install on this machine's Python 3.14). sr.Microphone is PyAudio-only, so the source
# below is SpeechRecognition's own AudioSource over a sounddevice stream.
class _Stream:
    """What SpeechRecognition reads from: read(frames) -> exactly frames * width bytes.

    The sound card fills a buffer from PortAudio's thread. discard() drops what piled up
    while nobody listened (Nova talking), unread() puts the words that interrupted Nova
    back in front, and a read that gets nothing for STALL_SECONDS raises so the listener
    reopens the device (an unplugged headset)."""

    STALL_SECONDS = 3.0
    WIDTH = 2

    def __init__(self, device: int | None, rate: int, blocksize: int = 0) -> None:
        import sounddevice

        self._buffer = bytearray()
        self._front = bytearray()
        self._ready = threading.Condition()
        self._closed = False
        self._raw = sounddevice.RawInputStream(samplerate=rate, channels=1, dtype="int16", device=device,
                                               blocksize=blocksize, callback=self._fill)
        self._raw.start()

    def _fill(self, data, _frames, _time, _status) -> None:
        with self._ready:
            self._buffer.extend(bytes(data))
            if len(self._buffer) > 16000 * self.WIDTH * 60:     # nobody read for a minute
                del self._buffer[: len(self._buffer) - 16000 * self.WIDTH * 10]
            self._ready.notify_all()

    def unread(self, data: bytes) -> None:
        self._front[:0] = data

    def read(self, frames: int) -> bytes:
        wanted = frames * self.WIDTH
        out = bytearray(self._front[:wanted])
        del self._front[:wanted]
        with self._ready:
            while len(out) + len(self._buffer) < wanted:
                if self._closed:
                    raise OSError("the microphone stream is closed")
                if not self._ready.wait(self.STALL_SECONDS):
                    raise OSError(f"the microphone sent nothing for {self.STALL_SECONDS:.0f}s")
            take = wanted - len(out)
            out.extend(self._buffer[:take])
            del self._buffer[:take]
        return bytes(out)

    def discard(self) -> int:
        with self._ready:
            dropped = len(self._buffer) + len(self._front)
            self._buffer.clear()
            self._front.clear()
        return dropped

    def close(self) -> None:
        with self._ready:
            self._closed = True
            self._ready.notify_all()
        try:
            self._raw.stop()
            self._raw.close()
        except Exception:
            pass


class Microphone(sr.AudioSource):
    """A drop-in for sr.Microphone(sample_rate=16000): 16-bit mono from one input."""

    def __init__(self, sample_rate: int = 16000, chunk_size: int = 1024, device: int | None = None) -> None:
        self.SAMPLE_RATE = sample_rate
        self.SAMPLE_WIDTH = 2
        self.CHUNK = chunk_size
        self.device = device
        self.stream: _Stream | None = None

    def __enter__(self) -> "Microphone":
        self.stream = _Stream(self.device, self.SAMPLE_RATE)
        return self

    def __exit__(self, *_exc) -> None:
        if self.stream is not None:
            self.stream.close()
            self.stream = None


# -- which microphone ----------------------------------------------------------------------
# A default input that is plugged in but hears nothing (an empty headset jack, a muted
# webcam microphone) reads near-digital silence; a quiet room never does. The same
# threshold as Linux: listen briefly and skip a silent one.
DEAD_RMS = 30.0
# Not devices: Windows' names for "whatever the default input is".
_ALIAS = re.compile(r"^(?:Microsoft Sound Mapper|Primary Sound Capture Driver)", re.I)


def sources() -> list[dict]:
    """Inputs as {index, name, default}, from the default input's host API only: Windows
    lists each device once per API (MME, DirectSound, WASAPI), and MME converts any
    rate, so 16 kHz always opens."""
    try:
        import sounddevice
    except (ImportError, OSError):
        return []
    try:
        default = sounddevice.query_devices(kind="input")
        devices = sounddevice.query_devices()
    except Exception:
        return []
    api = default["hostapi"]
    found = []
    for i, info in enumerate(devices):
        if info["max_input_channels"] > 0 and info["hostapi"] == api and not _ALIAS.match(info["name"]):
            found.append({"index": i, "name": str(info["name"]), "default": info["name"] == default["name"]})
    return found


def level(name: int | str, seconds: float = 0.5) -> float:
    """RMS of a short listen on one input, by index or name (nothing is kept); 0.0 if it won't open."""
    import numpy as np

    try:
        import sounddevice

        samples = sounddevice.rec(int(16000 * seconds), samplerate=16000, channels=1, dtype="int16",
                                  device=name, blocking=True)
    except Exception:
        return 0.0
    samples = samples.reshape(-1).astype(np.float32)
    samples = samples[len(samples) // 5:]          # a fresh stream's first moments can be silent
    return float(np.sqrt((samples ** 2).mean())) if len(samples) else 0.0


def input_muted() -> bool:
    """Is the default microphone muted in Windows? Then every input reads silence, and
    saying so is the whole fix."""
    try:
        from .media import _endpoint

        return bool(_endpoint(1).GetMute())
    except Exception:
        return False


def pick_source(wanted: str = "") -> tuple[int | None, str]:
    """(device index, why). None means Windows' default input.

    `wanted` is `[speech] microphone`: part of a device's name as Windows shows it."""
    found = sources()
    if wanted:
        key = wanted.lower()
        for src in found:
            if key in src["name"].lower():
                return src["index"], f"using {src['name']} ([speech] microphone)"
    default = next((src for src in found if src["default"]), None)
    if default is None or level(default["index"]) >= DEAD_RMS:
        return None, ""
    live = [(level(src["index"]), src) for src in found if not src["default"]]
    live = [(rms, src) for rms, src in live if rms >= DEAD_RMS]
    if not live:
        if input_muted():
            return None, (f"the microphone ({default['name']}) is muted in Windows: unmute it in "
                          f"Settings > System > Sound > Input, or with the microphone key")
        return None, f"the default input ({default['name']}) hears nothing"
    _rms, best = max(live, key=lambda pair: pair[0])
    return best["index"], (f"the default input ({default['name']}) hears nothing; using {best['name']}. "
                           f"Pick one for every app in Settings > System > Sound > Input")


def open_microphone(wanted: str = "", note=None) -> sr.AudioSource:
    """16 kHz mono, skipping a default input that hears nothing for one that hears the room."""
    try:
        import sounddevice  # noqa: F401  (PortAudio comes inside it)
    except (ImportError, OSError):
        return sr.Microphone(sample_rate=16000)
    index, why = pick_source(wanted)
    if why and note:
        note(why)
    return Microphone(sample_rate=16000, device=index)


def open_monitor(source: sr.AudioSource):
    """The echo-cancelled stream beside the microphone (not started), for talking over Nova."""
    from .echo import EchoCancelledMicrophone

    return EchoCancelledMicrophone()


def open_output(rate: int, channels: int):
    """A sound card to write PCM into: (stream, write, owner). write is None if none."""
    try:
        import sounddevice

        stream = sounddevice.RawOutputStream(samplerate=rate, channels=channels, dtype="int16")
        stream.start()
        return stream, stream.write, stream
    except Exception:
        pass
    try:
        import pyaudio

        audio = pyaudio.PyAudio()
        stream = audio.open(format=pyaudio.paInt16, channels=channels, rate=rate, output=True)
        return stream, stream.write, audio
    except Exception:
        return None, None, None


def close_output(stream, owner) -> None:
    if stream is None:
        return
    try:
        stream.stop()
        stream.close()
        return
    except Exception:
        pass
    try:
        stream.stop_stream()
        stream.close()
        owner.terminate()
    except Exception:
        pass
