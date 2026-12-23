"""Microphone in and speaker out through PortAudio."""

from __future__ import annotations

import speech_recognition as sr


def open_microphone(wanted: str = "", note=None) -> sr.AudioSource:
    """16 kHz mono from Windows' default input. `wanted` is Linux's: here Windows chooses."""
    return sr.Microphone(sample_rate=16000)


def open_monitor(source: sr.AudioSource):
    """None: there is no echo-cancelled stream here, so Nova can't be talked over."""
    return None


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
