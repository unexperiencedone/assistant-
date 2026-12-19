"""Continuously capture spoken requests and hand their transcripts to a callback.

A request is not the same as a phrase. People pause mid-sentence ("I want you
to... plan my week"), and ending the request at the first pause sends half a
sentence to the agent. So after each phrase:

  1. keep listening for `continuation_seconds`; if speech resumes, the new audio
     is appended to the same request (transcription of what we have so far runs
     in parallel, so this adds little delay)
  2. if the transcript still looks unfinished ("...", a trailing comma, or ends on
     a word like "to", "my", "the"), wait up to `incomplete_wait_seconds` more
  3. only then transcribe the whole request once, drop it if it looks like noise
     (see gate.py), and hand it on

Talking over Nova (barge-in). While Nova speaks, the ordinary stream is thrown away,
because it is full of Nova's own voice. A second, echo-cancelled stream
(linux/audio.py: EchoCancelledMicrophone) is watched instead by a speech detector
(vad.py). A quarter of a second of real speech on it cuts Nova off, and those words
become the start of the request the ordinary capture then records. If what was heard
turns out to be nothing (noise, someone else's voice), Nova carries on from the sentence
it was cut in, and that reply cannot be interrupted a second time.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable

import speech_recognition as sr

from ..config import SpeechSettings
from ..events import EventBus
from .gate import Transcript, rejection
from .transcriber import Transcriber
from .tts import Speaker

MAX_EXTENSIONS = 4          # how many times one request may be extended
MAX_REQUEST_SECONDS = 90    # hard cap on a single request's audio
THRESHOLD_CEILING = 3.0     # dynamic energy threshold may not exceed calibrated level x this
# Calibration in a quiet room lands at 60-600 here. One run measured 5562 (Nova's own
# greeting was playing), and at that level ordinary speech never counts as speech: the
# microphone looked dead until a restart. A reading above this is retried, then capped.
CALIBRATION_CEILING = 1500.0
# The speaker's last syllable and the room's echo of it outlast the audio data by a
# moment; listening resumes this long after Nova stops, on freshly flushed audio.
ECHO_TAIL = 0.35
# How much of the echo-cancelled stream is kept from before the interruption was certain:
# the detector needs a quarter of a second of speech to decide, and the first word began
# a little before the detector noticed it. 25 frames of 32 ms.
PREROLL_FRAMES = 25


class _NovaSpoke(Exception):
    """Nova started talking mid-capture: what is being captured is now its own voice."""

# Words a finished request almost never ends on. Deliberately excludes words that
# end real questions and answers ("what time is it", "yes I can", "open this").
_DANGLING = {
    "a", "an", "the", "to", "of", "for", "at", "by", "with", "from", "into",
    "and", "or", "but", "because", "than",
    "my", "your", "our", "their",
    "want", "wanna", "need", "gonna",
    "um", "uh", "er", "erm", "hmm",
}
_TRAILING_OFF = re.compile(r"(\.\.\.|…|,|-)\s*$")


def looks_unfinished(text: str) -> bool:
    text = text.strip()
    if not text:
        return False
    if _TRAILING_OFF.search(text):
        return True
    words = re.findall(r"[a-zA-Z']+", text.lower())
    return bool(words) and words[-1] in _DANGLING


def open_microphone(wanted: str = "", note=None) -> sr.AudioSource:
    """16 kHz mono from the default microphone. Linux reads it from PipeWire directly
    (assistant/linux/audio.py), because sr.Microphone needs PyAudio and PortAudio, and
    skips a default input that hears nothing (an empty headphone jack)."""
    import sys

    if sys.platform.startswith("linux"):
        from ..linux.audio import PipeWireMicrophone, available, pick_source

        if available():
            target, why = pick_source(wanted)
            if why and note:
                note(why)
            return PipeWireMicrophone(sample_rate=16000, target=target)
    return sr.Microphone(sample_rate=16000)


def join_audio(pieces: list[sr.AudioData]) -> sr.AudioData:
    first = pieces[0]
    if len(pieces) == 1:
        return first
    raw = b"".join(p.get_raw_data(first.sample_rate, first.sample_width) for p in pieces)
    return sr.AudioData(raw, first.sample_rate, first.sample_width)


class MicrophoneListener:
    def __init__(
        self,
        settings: SpeechSettings,
        transcriber: Transcriber,
        speaker: Speaker,
        bus: EventBus,
        on_utterance: Callable[[str], None],
        voice: Any = None,
    ) -> None:
        self.settings = settings
        self.transcriber = transcriber
        self.speaker = speaker
        self.bus = bus
        self.on_utterance = on_utterance
        # Whose voice (audio/voiceid.py). Its voiceprint is computed alongside Whisper, on
        # the same audio, so checking it costs no extra wait after you stop speaking.
        self.voice = voice
        self._voice_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voiceid")
        self._voice_job: Future | None = None
        self._last_audio: sr.AudioData | None = None
        self.muted = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="microphone", daemon=True)
        self._transcribe_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="transcribe")
        self._calibrated_threshold = float(settings.energy_threshold)
        # Barge-in: the echo-cancelled stream and its speech detector, opened with the
        # microphone. `_barge_off` holds it off for the rest of a reply that was already
        # interrupted once by something that turned out not to be a request.
        self._monitor: Any = None
        self._vad: Any = None
        self._barge_off = False

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def make_recognizer(self) -> sr.Recognizer:
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = self.settings.energy_threshold
        recognizer.dynamic_energy_threshold = True
        recognizer.pause_threshold = self.settings.pause_threshold
        recognizer.non_speaking_duration = min(0.5, self.settings.pause_threshold)
        return recognizer

    # -- main loop --------------------------------------------------------------------
    def _run(self) -> None:
        """Keep a microphone open for the life of the process.

        A device that stalls or disappears used to end this thread, and Nova went deaf
        until a restart. Now the device is reopened, with a growing pause between tries.
        """
        delay = 1.0
        while not self._stop.is_set():
            try:
                source = open_microphone(getattr(self.settings, "microphone", ""),
                                         lambda why: self.bus.log(f"Microphone: {why}."))
            except Exception as exc:
                self.bus.log(f"No microphone available: {exc}. Type commands instead.", "error")
                return
            started = time.monotonic()
            try:
                self._open_monitor(source)
                with source:
                    self._listen_forever(source)
            except Exception as exc:
                self.bus.log(f"Microphone stopped ({exc}); reopening it.", "warn")
            finally:
                self._close_monitor()
            if time.monotonic() - started > 30:
                delay = 1.0                     # it had been working: retry promptly
            self._stop.wait(delay)
            delay = min(delay * 2, 15.0)

    # -- talking over Nova ----------------------------------------------------------------
    def _open_monitor(self, source: sr.AudioSource) -> None:
        """Open the echo-cancelled stream beside the microphone. Any failure leaves Nova
        exactly as it was before barge-in existed: deaf while it talks, fine otherwise."""
        self._close_monitor()
        if not getattr(self.settings, "barge_in", True) or not hasattr(source, "target"):
            return                      # switched off, or not the PipeWire microphone
        try:
            from ..linux.audio import EchoCancelledMicrophone
            from .vad import StreamVad

            monitor = EchoCancelledMicrophone(target=getattr(source, "target", ""))
            if not monitor.start():
                self.bus.log("Barge-in is off: PipeWire's echo canceller didn't start, so Nova "
                             "can't hear you while it talks.", "warn")
                return
            self._vad = StreamVad()
            self._monitor = monitor
            self.bus.log("Barge-in is on: talk over Nova and it stops to listen.")
        except Exception as exc:
            self._close_monitor()
            self.bus.log(f"Barge-in is off ({exc.__class__.__name__}: {exc}).", "warn")

    def _close_monitor(self) -> None:
        monitor, self._monitor, self._vad = self._monitor, None, None
        if monitor is not None:
            monitor.close()

    def _watch_for_interruption(self) -> bytes | None:
        """Block while Nova talks, listening for the user on the echo-cancelled stream.

        Returns the audio of the interruption (Nova has been cut off and is silent by
        then), or None when Nova finished without one."""
        monitor, vad = self._monitor, self._vad
        if monitor is None or vad is None or self._barge_off or self.muted.is_set() or not self.speaker.is_busy:
            return None
        from .vad import FRAME, SpeechRun, rms

        run = SpeechRun(needed_ms=int(getattr(self.settings, "barge_in_ms", 250)))
        recent: deque[bytes] = deque(maxlen=PREROLL_FRAMES)
        try:
            vad.reset()
            monitor.discard()
            while True:
                if not self.speaker.is_busy or self.muted.is_set() or self._stop.is_set():
                    return None
                frame = monitor.read(FRAME)
                recent.append(frame)
                if run.hear(vad.probability(frame), rms(frame)):
                    break
            self.speaker.interrupt()
            heard = list(recent)
            # Keep recording until the speaker is really silent, so no word is lost in
            # the moment between deciding and Nova going quiet.
            deadline = time.monotonic() + 1.0
            while self.speaker.is_busy and time.monotonic() < deadline:
                heard.append(monitor.read(FRAME))
        except Exception as exc:
            self.bus.log(f"Barge-in stopped working ({exc.__class__.__name__}: {exc}); "
                         "Nova is back to not hearing you while it talks.", "warn")
            self._close_monitor()
            return None
        return b"".join(heard)

    def _false_alarm(self, why: str, text: str = "") -> None:
        """What cut Nova off was not a request. Say the rest, and don't be cut off again
        by the same thing: this reply now runs to its end.

        Unless the words were "stop". The first live try (2026-11-13) was the owner saying
        "Ok, stop now!" over a long reply: Nova stopped, the two-second sentence scored
        0.28 against the voiceprint, it was dropped as "not your voice", and Nova started
        talking again. Being told to be quiet needs no proof of who said it: the worst a
        stranger can do with it is make Nova stop talking.
        """
        if text and "not your voice" in why:
            from ..intents import match_intent

            intent = match_intent(text)
            if intent is not None and intent.name == "stop_speaking":
                self.speaker.stop()         # drops what interrupt() kept, so nothing resumes
                self.bus.publish("barge_in", stage="stopped", reason=why)
                self.bus.log("Barge-in: told to stop; staying quiet.")
                return
        self._barge_off = True
        resumed = self.speaker.resume()
        self.bus.publish("barge_in", stage="false_alarm", reason=why, resumed=resumed)
        self.bus.log(f"Barge-in: false alarm ({why}); {'carrying on' if resumed else 'nothing left to say'}.")

    def _calibrate(self, recognizer: sr.Recognizer, source: sr.AudioSource) -> None:
        self.speaker.wait_idle(timeout=20)      # never measure the room while Nova talks
        self._flush(source)
        self.bus.log("Calibrating microphone for background noise, stay quiet...")
        for attempt in range(2):
            recognizer.adjust_for_ambient_noise(source, duration=1.0)
            if recognizer.energy_threshold <= CALIBRATION_CEILING:
                break
            if attempt == 0:
                self.bus.log(f"Calibration read {recognizer.energy_threshold:.0f}, too loud to be the room; again.")
                self.speaker.wait_idle(timeout=10)
                self._flush(source)
        recognizer.energy_threshold = min(recognizer.energy_threshold, CALIBRATION_CEILING)
        self._calibrated_threshold = recognizer.energy_threshold
        self.bus.log(f"Microphone ready (energy threshold {recognizer.energy_threshold:.0f}).")

    def _quiet(self) -> bool:
        """Has Nova been silent long enough that what the mic hears is the room?"""
        if self.muted.is_set() or self.speaker.is_busy:
            return False
        return time.time() - self.speaker.last_active_at >= ECHO_TAIL

    @staticmethod
    def _flush(source: sr.AudioSource) -> None:
        """Drop audio recorded while nobody was listening (Nova's own voice, mostly)."""
        stream = getattr(source, "stream", None)
        if stream is not None and hasattr(stream, "discard"):
            stream.discard()

    def _listen_forever(self, source: sr.AudioSource) -> None:
        recognizer = self.make_recognizer()
        self._calibrate(recognizer, source)
        while not self._stop.is_set():
            # Half-duplex: never listen while the assistant is talking, otherwise it
            # transcribes its own voice. The device keeps recording meanwhile, so what it
            # recorded is thrown away rather than heard as the next request.
            barged = False
            if not self._quiet():
                interruption = self._watch_for_interruption()
                if interruption is None:
                    self._flush(source)
                    time.sleep(0.05)
                    continue
                # The user spoke over Nova and Nova has stopped. What the plain stream
                # holds is Nova's voice, so it goes; what the cancelled stream heard is
                # the start of the request, so it is read first.
                barged = True
                self._flush(source)
                source.stream.unread(interruption)
                self.bus.publish("barge_in", stage="heard")
            else:
                self._barge_off = False     # quiet again: the next reply can be interrupted
                self._flush(source)
            self.bus.status("listening")
            started = time.time()
            try:
                heard = self.capture_request(recognizer, source)
            except _NovaSpoke:
                self.bus.publish("mic", level=0.0, speaking=False)
                continue                    # dropped before Whisper ever saw it
            if heard is None:
                if barged:
                    self._false_alarm("no words in it")
                continue
            if self.speaker.last_active_at >= started:
                continue  # the assistant spoke during this capture: likely an echo
            verdict = self._voice_verdict(heard)
            if verdict is not None and verdict.kind == "enrol":
                # A sample for the voiceprint, not a request.
                if verdict.reason:
                    self.bus.publish("heard", text=heard.text, accepted=False, reason=verdict.reason)
                continue
            reason = rejection(heard, self.settings.min_avg_logprob)
            if not reason and verdict is not None and verdict.kind == "reject":
                reason = verdict.reason
            if reason:
                self.bus.publish("heard", text=heard.text, accepted=False, reason=reason)
                self.bus.log(f"(ignored: {reason}) {heard.text[:80]}")
                if barged:
                    self._false_alarm(reason, heard.text)
                continue
            if barged:
                self.bus.publish("barge_in", stage="accepted", text=heard.text)
            self.on_utterance(heard.text)

    # -- whose voice ------------------------------------------------------------------------
    def _start_voice(self, audio: sr.AudioData) -> None:
        """Begin the voiceprint for this audio; a newer piece of the same request replaces it."""
        self._last_audio = audio
        if self.voice is None or not self.voice.wanted:
            return
        if self._voice_job is not None:
            self._voice_job.cancel()      # only if it hasn't started; otherwise it just finishes
        pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
        self._voice_job = self._voice_pool.submit(self.voice.embed, pcm)

    def _voice_verdict(self, heard: Transcript):
        if self.voice is None or self._last_audio is None or not self.voice.wanted:
            return None
        from .voiceid import speech_only

        pcm = self._last_audio.get_raw_data(convert_rate=16000, convert_width=2)
        # Mostly not speech (music, a long pause): judge the speech alone, from scratch.
        cropped = speech_only(pcm, heard.spans)
        if cropped is not None:
            return self.voice.hear(cropped, text=heard.text)
        vec = None
        try:
            vec = self._voice_job.result(timeout=5) if self._voice_job is not None else None
        except Exception as exc:          # a cancelled or failed job: judge from scratch
            self.bus.log(f"voice check: computing again ({exc.__class__.__name__})")
        return self.voice.hear(pcm, text=heard.text, vec=vec)

    def capture_request(self, recognizer: sr.Recognizer, source: sr.AudioSource) -> Transcript | None:
        """Listen until the user has finished a whole request. None if nothing was said."""
        first = self._listen(recognizer, source, timeout=1)
        if first is None:
            return None
        pieces = [first]
        extensions = 0
        pending: Future[Transcript] = self._transcribe_pool.submit(self._safe_transcribe, first)
        self._start_voice(first)

        while True:
            nxt = self._listen(recognizer, source, timeout=self.settings.continuation_seconds)
            if nxt is not None and self._room_for(pieces):
                pieces.append(nxt)
                joined = join_audio(pieces)
                pending = self._retranscribe(pending, joined)
                self._start_voice(joined)
                continue

            self.bus.status("transcribing")
            heard = pending.result()
            text = heard.text
            if extensions < MAX_EXTENSIONS and looks_unfinished(text) and self._room_for(pieces):
                extra_wait = max(0.0, self.settings.incomplete_wait_seconds - self.settings.continuation_seconds)
                self.bus.status("listening")
                self.bus.log(f'Waiting for the rest of: "{text}"')
                nxt = self._listen(recognizer, source, timeout=extra_wait)
                if nxt is not None:
                    pieces.append(nxt)
                    extensions += 1
                    joined = join_audio(pieces)
                    pending = self._retranscribe(pending, joined)
                    self._start_voice(joined)
                    continue
            return heard if text else None

    # -- helpers ------------------------------------------------------------------------
    def _listen(self, recognizer: sr.Recognizer, source: sr.AudioSource, timeout: float) -> sr.AudioData | None:
        if timeout <= 0:
            return None  # SpeechRecognition treats timeout=0 as "wait forever"
        # Dynamic adjustment happens between phrases; an echo or a door slam must not push
        # the threshold so high that quiet words count as silence.
        recognizer.energy_threshold = min(recognizer.energy_threshold, self._calibrated_threshold * THRESHOLD_CEILING)
        try:
            # Streaming gives us the phrase chunk by chunk, so the canvas can show a live
            # level while you speak instead of only a "listening" label.
            chunks = list(self._stream(recognizer, source, timeout))
        except sr.WaitTimeoutError:
            self.bus.publish("mic", level=0.0, speaking=False)
            return None
        if not chunks:
            return None
        audio = sr.AudioData(b"".join(c.frame_data for c in chunks), chunks[0].sample_rate, chunks[0].sample_width)
        self.bus.publish("mic", level=0.0, speaking=False)
        return audio if audio.frame_data else None

    def _stream(self, recognizer: sr.Recognizer, source: sr.AudioSource, timeout: float):
        last_published = 0.0
        for chunk in recognizer.listen(source, timeout=timeout,
                                       phrase_time_limit=self.settings.phrase_time_limit, stream=True):
            if self.speaker.is_busy or self.muted.is_set():
                # Nova began a reply (or a reminder) while this phrase was open. Before,
                # the capture ran on through the whole reply, then Whisper transcribed it,
                # then it was thrown away as an echo: seconds in which a real request
                # could not be heard.
                raise _NovaSpoke()
            now = time.time()
            if now - last_published > 0.1:  # ~10 updates a second is plenty for a meter
                last_published = now
                self.bus.publish("mic", level=self._level(chunk, recognizer.energy_threshold), speaking=True)
            yield chunk

    @staticmethod
    def _level(chunk: sr.AudioData, threshold: float) -> float:
        """0..1, where ~0.5 is the level at which speech is detected."""
        import audioop

        rms = audioop.rms(chunk.frame_data, chunk.sample_width)
        return round(min(1.0, (rms / max(threshold, 1.0)) * 0.5), 3)

    @staticmethod
    def _room_for(pieces: list[sr.AudioData]) -> bool:
        seconds = sum(len(p.frame_data) / (p.sample_rate * p.sample_width) for p in pieces)
        return seconds < MAX_REQUEST_SECONDS

    def _retranscribe(self, pending: Future, joined: sr.AudioData) -> Future:
        """Transcribe the longer clip, dropping the shorter one's job if it hasn't started.
        Each piece of a long capture used to queue a full transcription of everything so
        far, and none was ever dropped: a TV in the room kept Whisper at 200 % CPU for a
        minute at a time, and the laptop at 92 °C (2026-12-05)."""
        pending.cancel()          # a no-op once it is running; that one finishes
        return self._transcribe_pool.submit(self._safe_transcribe, joined)

    def _safe_transcribe(self, audio: sr.AudioData) -> Transcript:
        try:
            return self.transcriber.transcribe(audio)
        except Exception as exc:
            self.bus.log(f"Transcription failed: {exc}", "warn")
            return Transcript("")
