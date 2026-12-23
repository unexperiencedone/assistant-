"""The local voice on Windows: SAPI, through COM."""

from __future__ import annotations

import threading
from pathlib import Path


class SapiVoice:
    """Asynchronous speech that can be purged mid-word. Made and used on one thread: COM."""

    name = "SAPI"
    ASYNC, PURGE, NOT_XML = 1, 2, 16

    def __init__(self, voice_contains: str = "", rate: int = 0, volume: int = 100) -> None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        self._pump = comtypes.client.PumpEvents
        self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
        wanted = (voice_contains or "").lower()
        if wanted:
            tokens = self._voice.GetVoices()
            for i in range(tokens.Count):
                if wanted in tokens.Item(i).GetDescription().lower():
                    self._voice.Voice = tokens.Item(i)
                    break
        self._voice.Rate = max(-10, min(10, rate))
        self._voice.Volume = max(0, min(100, volume))

    def speak(self, text: str, interrupt: threading.Event) -> None:
        """Speak synchronously; return early once `interrupt` is set."""
        self._voice.Speak(text, self.ASYNC | self.NOT_XML)
        # SAPI signals completion through window messages on this (single-threaded COM)
        # thread; without pumping them WaitUntilDone never reports done, is_busy stays
        # True forever, and the half-duplex microphone never gets to listen.
        while not self._voice.WaitUntilDone(0):
            if interrupt.is_set():
                self._voice.Speak("", self.ASYNC | self.PURGE)
                return
            self._pump(0.05)

    def close(self) -> None:
        pass


def make_local_voice(settings, data_dir: Path) -> SapiVoice:
    return SapiVoice(settings.voice_contains, settings.rate, settings.volume)


def list_voices(data_dir: Path) -> str:
    import comtypes.client

    tokens = comtypes.client.CreateObject("SAPI.SpVoice").GetVoices()
    names = [tokens.Item(i).GetDescription() for i in range(tokens.Count)]
    return "\n".join(names) + "\n\nSet part of a name as voice_contains under [voice] in config.toml."
