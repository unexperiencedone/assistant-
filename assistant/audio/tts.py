"""Text-to-speech with a background queue and instant interruption.

Speech is local: SAPI on Windows, Piper (a neural voice run on the CPU) on Linux, pyttsx3
elsewhere. A
cloud voice sounds better but the free tiers rate-limit within a few sentences,
which leaves Nova silent mid-reply, so naturalness comes from punctuation instead
(see `_for_speech`). Local speech also costs nothing and never waits on a network.

The speech engine is created and used only inside the worker thread, which is
what both SAPI (COM) and pyttsx3 require.
"""

from __future__ import annotations

import queue
import re
import sys
import threading
import time
from abc import ABC, abstractmethod

from ..config import VoiceSettings
from ..events import EventBus


_SPOKEN_SYMBOLS = {"&": " and ", "%": " percent ", "@": " at ", "+": " plus ", "=": " equals ", "×": " times "}


def _for_speech(text: str) -> str:
    """Make text sound like speech: no markdown or symbols, and punctuation where a
    person would pause. Speech engines take their rhythm from commas and full stops,
    so text without them is read as one breathless run-on."""
    text = re.sub(r"```.*?```", " (code omitted) ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>|~]+", "", text)
    # Square brackets are left alone: a delivery tag like [long pause] is meaningful to
    # a neural voice and is stripped further down the chain for one that isn't.
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)        # list bullets read as pauses, not dashes
    text = re.sub(r"\s+[-–—]\s+", ", ", text)                   # dashes become commas
    text = re.sub(r"\.{3,}|…", ",", text)                       # trailing off -> a short pause
    # Punctuation inside a number is not punctuation. The rules further down put a
    # space after every comma and colon, which is right between words and wrong inside
    # a figure: "10,000" became "10, 000" and was read as "ten, zero zero zero", and
    # "02:53" became "02: 53". Both are handled here, before those rules run.
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)      # 10,000 -> 10000
    text = re.sub(r"\b0(\d:\d\d)", r"\1", text)               # 02:53 -> 2:53
    for symbol, spoken in _SPOKEN_SYMBOLS.items():
        text = text.replace(symbol, spoken)
    # A line break is a sentence boundary; without punctuation the voice runs straight on.
    # Lines that already end in punctuation just get a space.
    text = re.sub(r"(\S)[ \t]*\n+[ \t]*", lambda m: m.group(1) + (" " if m.group(1) in ".,:;!?" else ". "), text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)                # no space before punctuation
    text = re.sub(r"([,!?;])(?=\S)", r"\1 ", text)               # space after, except inside file.ext
    # A colon between digits is a clock, not punctuation. Spacing it turned "2:53" into
    # "2: 53", which is read with a pause in the middle of the time.
    text = re.sub(r"(?<!\d):(?=\S)", ": ", text)
    text = re.sub(r"\.(?=[A-Z])", ". ", text)                    # sentence break, not "notes.txt"
    text = re.sub(r"\s+", " ", text).strip(" ,;:")
    if text and text[-1] not in ".!?":
        text += "."
    return text


# Roughly how fast the voice gets through text, counted in characters. Only used to guess
# which sentence a cut-off line had reached; a guess that is early repeats a sentence, one
# that is late would skip words, so it leans early.
CHARS_PER_SECOND = 13.0
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def unsaid_part(text: str, spoken_for: float) -> str:
    """The sentences of `text` not yet finished after `spoken_for` seconds of speaking."""
    if spoken_for <= 0:
        return text
    reached = spoken_for * CHARS_PER_SECOND
    sentences = _SENTENCE_END.split(text)
    position = 0.0
    for index, sentence in enumerate(sentences):
        position += len(sentence) + 1
        if position > reached:
            return " ".join(sentences[index:]).strip()
    return ""


class Speaker(ABC):
    def __init__(self, settings: VoiceSettings, bus: EventBus) -> None:
        self.settings = settings
        self.bus = bus
        self._queue: queue.Queue[str] = queue.Queue()
        self._interrupt = threading.Event()
        self._speaking = threading.Event()
        self.last_active_at = 0.0  # used by the mic to discard self-heard audio
        # Which voice spoke the last line, and how (FishSpeaker sets these per line), so
        # the delivery record can say whether its tags were performed or stripped.
        self.last_engine = "local"
        self.last_how = ""
        # The line being spoken and when it started, for interrupt() and resume().
        self._current: tuple | None = None
        self._current_since = 0.0
        self._cut: list[tuple] = []     # what the last interrupt() left unsaid
        self._thread = threading.Thread(target=self._worker, name="tts", daemon=True)
        self._thread.start()

    # -- public API -------------------------------------------------------
    # Whether this voice performs delivery tags. Only Fish does; the local voices strip them.
    performs_tags = False

    def say(self, text: str) -> None:
        """Every spoken line comes through here, from any brain, automation or reminder,
        so this is where its delivery tags are checked (persona/tagcheck.py)."""
        from ..persona import delivery, tagcheck

        checked = tagcheck.check(delivery.normalise(text), add=self.performs_tags)
        text = _for_speech(checked.text)
        if text:
            self._queue.put((text, checked))

    def stop(self) -> None:
        """Drop anything queued and cut off the current sentence."""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._interrupt.set()

    def interrupt(self) -> list[tuple]:
        """Stop like stop(), but give back what went unsaid, so it can be picked up again
        if the interruption turns out to be nothing (resume()).

        Each entry is (text, checked, seconds_spoken): the line in progress with how long
        it had been playing, then the queued lines with 0.
        """
        unsaid: list[tuple] = []
        current = self._current
        if current is not None and self._speaking.is_set():
            unsaid.append((current[0], current[1], max(0.0, time.time() - self._current_since)))
        while True:
            try:
                text, checked = self._queue.get_nowait()
            except queue.Empty:
                break
            unsaid.append((text, checked, 0.0))
        self._interrupt.set()
        self._cut = unsaid
        return unsaid

    def resume(self) -> bool:
        """Carry on after a false alarm: the line that was cut restarts at the sentence it
        was in, and the queued lines follow. Straight onto the queue, since these lines
        already went through say()'s tag check. True if there was anything left to say."""
        unsaid, self._cut = self._cut, []
        said = False
        for text, checked, spoken_for in unsaid:
            rest = unsaid_part(text, spoken_for)
            if rest:
                self._queue.put((rest, checked))
                said = True
        return said

    @property
    def is_busy(self) -> bool:
        return self._speaking.is_set() or not self._queue.empty()

    def wait_idle(self, timeout: float = 30) -> None:
        deadline = time.time() + timeout
        while self.is_busy and time.time() < deadline:
            time.sleep(0.05)

    # -- worker -----------------------------------------------------------
    def _worker(self) -> None:
        try:
            self._open()
        except Exception as exc:
            self.bus.log(f"Text-to-speech failed to start: {exc}", "error")
            return
        while True:
            text, checked = self._queue.get()
            self._interrupt.clear()
            self._current, self._current_since = (text, checked), time.time()
            self._speaking.set()
            self.last_active_at = time.time()
            self.bus.status("speaking")
            try:
                self._speak(text)
            except Exception as exc:
                self.bus.log(f"Speech error: {exc}", "warn")
            else:
                self._record(checked)
            finally:
                self.last_active_at = time.time()
                if self._queue.empty():
                    self._speaking.clear()
                    self.bus.status("idle")  # the microphone switches this to "listening" when it resumes

    def _record(self, checked) -> None:
        from ..paths import APP_DIR
        from ..persona import tagcheck

        tagcheck.record(APP_DIR / "data" / "delivery.jsonl", checked, self.last_engine, self.last_how)
        if checked.added or checked.renamed or checked.dropped or checked.unbracketed:
            parts = [f"{k} {', '.join(v)}" for k, v in (("added", checked.added), ("renamed", checked.renamed),
                                                         ("dropped", checked.dropped),
                                                         ("unbracketed", checked.unbracketed)) if v]
            self.bus.log("delivery tags: " + "; ".join(parts))

    @abstractmethod
    def _open(self) -> None: ...

    @abstractmethod
    def _speak(self, text: str) -> None:
        """Speak synchronously, returning early once self._interrupt is set."""


class SapiSpeaker(Speaker):
    """Windows SAPI via COM: asynchronous speech that can be purged mid-word."""

    ASYNC, PURGE, NOT_XML = 1, 2, 16

    def _open(self) -> None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        self._pump = comtypes.client.PumpEvents
        self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
        wanted = self.settings.voice_contains.lower()
        if wanted:
            tokens = self._voice.GetVoices()
            for i in range(tokens.Count):
                if wanted in tokens.Item(i).GetDescription().lower():
                    self._voice.Voice = tokens.Item(i)
                    break
        self._voice.Rate = max(-10, min(10, self.settings.rate))
        self._voice.Volume = max(0, min(100, self.settings.volume))

    def _speak(self, text: str) -> None:
        self._voice.Speak(text, self.ASYNC | self.NOT_XML)
        # SAPI signals completion through window messages on this (single-threaded COM)
        # thread; without pumping them WaitUntilDone never reports done, is_busy stays
        # True forever, and the half-duplex microphone never gets to listen.
        while not self._voice.WaitUntilDone(0):
            if self._interrupt.is_set():
                self._voice.Speak("", self.ASYNC | self.PURGE)
                return
            self._pump(0.05)


class Pyttsx3Speaker(Speaker):
    """Cross-platform fallback (espeak / nsss / sapi5 under the hood)."""

    def _open(self) -> None:
        import pyttsx3

        self._engine = pyttsx3.init()
        wanted = self.settings.voice_contains.lower()
        if wanted:
            for voice in self._engine.getProperty("voices"):
                if wanted in voice.name.lower():
                    self._engine.setProperty("voice", voice.id)
                    break
        if self.settings.rate > 20:
            self._engine.setProperty("rate", self.settings.rate)
        self._engine.setProperty("volume", self.settings.volume / 100)
        # Checked between words, on the engine's own loop.
        self._engine.connect("started-word", lambda **_: self._interrupt.is_set() and self._engine.stop())

    def _speak(self, text: str) -> None:
        self._engine.say(text)
        self._engine.runAndWait()


class LinuxSpeaker(Speaker):
    """Piper, or speech-dispatcher if Piper isn't available (assistant/linux/voices.py)."""

    def _open(self) -> None:
        from ..linux.voices import make_local_voice
        from ..paths import APP_DIR

        self._voice = make_local_voice(self.settings, APP_DIR / "data")
        self.bus.log(f"Local voice: {self._voice.name}.")

    def _speak(self, text: str) -> None:
        from .fish import strip_tags

        spoken = strip_tags(text)   # delivery tags are for a neural cloud voice, not read aloud
        if spoken:
            self._voice.speak(spoken, self._interrupt)


def list_installed_voices() -> str:
    """`python main.py voices`: the voices on this machine, for voice_contains."""
    if sys.platform.startswith("linux"):
        from ..linux.voices import list_voices
        from ..paths import APP_DIR

        return list_voices(APP_DIR / "data")
    if sys.platform != "win32":
        import pyttsx3

        return "\n".join(v.name for v in pyttsx3.init().getProperty("voices"))
    import comtypes.client

    voice = comtypes.client.CreateObject("SAPI.SpVoice")
    tokens = voice.GetVoices()
    names = [tokens.Item(i).GetDescription() for i in range(tokens.Count)]
    return "\n".join(names) + "\n\nSet part of a name as voice_contains under [voice] in config.toml."


def make_speaker(settings: VoiceSettings, bus: EventBus) -> Speaker:
    """`engine` picks the voice: fish (neural, falls back to the local one), sapi/local, pyttsx3, auto."""
    if settings.engine == "fish" and (sys.platform == "win32" or sys.platform.startswith("linux")):
        from .fish import FishSpeaker

        return FishSpeaker(settings, bus)
    if sys.platform.startswith("linux") and settings.engine != "pyttsx3":
        return LinuxSpeaker(settings, bus)
    if settings.engine == "pyttsx3" or sys.platform != "win32":
        return Pyttsx3Speaker(settings, bus)
    return SapiSpeaker(settings, bus)
