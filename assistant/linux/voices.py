"""The local voice on Linux: what SAPI's Zira was on Windows.

Nova's rule is that a local voice always exists underneath any cloud one: instant, free,
and never rate-limited, so a reply can't go silent halfway (audio/tts.py). Linux has no
SAPI, and its default (espeak-ng behind speech-dispatcher) sounds like 1995. Piper is a
small neural voice that runs on the CPU in real time, so it keeps the rule without
making the fallback a punishment:

    PiperVoice      neural, on this machine, data/models/piper/<voice>.onnx (~60 MB, once)
    DispatcherVoice speech-dispatcher's spd-say, which every Ubuntu has

`[voice] local_voice` picks the Piper model by name; `voice_contains` still picks a
speech-dispatcher voice when Piper isn't there.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path

log = logging.getLogger("nova.linux.voices")

DEFAULT_PIPER = "en_US-lessac-medium"
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{locale}/{name}/{quality}/{voice}"


class LocalVoice(ABC):
    name = "local"

    @abstractmethod
    def speak(self, text: str, interrupt: threading.Event) -> None:
        """Speak synchronously; return early once `interrupt` is set."""

    def close(self) -> None:
        pass


def piper_model(voice: str, folder: Path) -> Path:
    return folder / f"{voice}.onnx"


def download_piper(voice: str, folder: Path) -> Path:
    """Fetch a Piper voice once (model + config). Returns the model path."""
    import urllib.request

    lang_region, name, quality = voice.split("-", 2)
    folder.mkdir(parents=True, exist_ok=True)
    for suffix in (".onnx.json", ".onnx"):
        target = folder / f"{voice}{suffix}"
        if target.exists() and target.stat().st_size > 0:
            continue
        url = PIPER_URL.format(lang=lang_region.split("_")[0], locale=lang_region, name=name,
                               quality=quality, voice=f"{voice}{suffix}")
        partial = target.with_suffix(target.suffix + ".part")
        urllib.request.urlretrieve(url, partial)
        partial.replace(target)
    return piper_model(voice, folder)


class PiperVoice(LocalVoice):
    name = "piper"

    def __init__(self, model: Path, rate: int = 0, volume: int = 100) -> None:
        from piper import PiperVoice as _Piper
        from piper import SynthesisConfig

        from .audio import PcmPlayer

        self._voice = _Piper.load(str(model))
        self.sample_rate = int(self._voice.config.sample_rate)
        # rate is SAPI's -10..10; Piper's length_scale is the inverse of speed.
        speed = 1.0 + max(-10, min(10, int(rate))) * 0.05
        self._config = SynthesisConfig(length_scale=1.0 / max(0.5, speed), volume=max(0, min(100, volume)) / 100)
        self._player = PcmPlayer(self.sample_rate)

    def speak(self, text: str, interrupt: threading.Event) -> None:
        self._player.begin()
        try:
            for chunk in self._voice.synthesize(text, self._config):   # one chunk per sentence
                if interrupt.is_set():
                    break
                self._player.write(chunk.audio_int16_bytes)
        except (OSError, BrokenPipeError):
            self._player.stop()
            return
        self._player.wait_played(interrupt)

    def close(self) -> None:
        self._player.stop()


class DispatcherVoice(LocalVoice):
    name = "speech-dispatcher"

    def __init__(self, voice_contains: str = "", rate: int = 0, volume: int = 100) -> None:
        if not shutil.which("spd-say"):
            raise OSError("speech-dispatcher (spd-say) isn't installed")
        self.args = ["spd-say", "--wait", "-r", str(max(-100, min(100, int(rate) * 10))),
                     "-i", str(max(-100, min(100, int(volume) * 2 - 100)))]
        if voice_contains:
            self.args += ["-y", voice_contains]
        else:
            self.args += ["-t", "female1"]

    def speak(self, text: str, interrupt: threading.Event) -> None:
        proc = subprocess.Popen([*self.args, "--", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while proc.poll() is None:
            if interrupt.is_set():
                subprocess.run(["spd-say", "--cancel"], capture_output=True, timeout=2)
                proc.kill()
                return
            time.sleep(0.05)


def make_local_voice(settings, data_dir: Path) -> LocalVoice:
    """Piper if its model is here (or can be fetched), else speech-dispatcher."""
    name = (getattr(settings, "local_voice", "") or DEFAULT_PIPER).strip()
    folder = data_dir / "models" / "piper"
    if name.lower() not in ("spd", "speech-dispatcher", "espeak"):
        try:
            model = piper_model(name, folder)
            if not model.exists():
                model = download_piper(name, folder)
            return PiperVoice(model, getattr(settings, "rate", 0), getattr(settings, "volume", 100))
        except Exception as error:
            log.warning("Piper voice %s unavailable, using speech-dispatcher: %s", name, error)
    return DispatcherVoice(getattr(settings, "voice_contains", "") if name.lower() in ("spd", "speech-dispatcher") else "",
                           getattr(settings, "rate", 0), getattr(settings, "volume", 100))


def list_voices(data_dir: Path) -> str:
    lines = ["Piper (neural, local): set [voice] local_voice to one of these, or any name from",
             "https://huggingface.co/rhasspy/piper-voices (downloaded on first use):"]
    folder = data_dir / "models" / "piper"
    installed = sorted(p.stem for p in folder.glob("*.onnx")) if folder.is_dir() else []
    lines += [f"  {v}  (installed)" for v in installed] or [f"  {DEFAULT_PIPER}  (default, not downloaded yet)"]
    try:
        out = subprocess.run(["spd-say", "-L"], capture_output=True, text=True, timeout=5).stdout
        names = [line.split()[0] for line in out.splitlines()[1:] if line.strip()]
        if names:
            lines += ["", "speech-dispatcher (local_voice = \"spd\", voice_contains = <name>):",
                      "  " + ", ".join(names[:30]) + (" ..." if len(names) > 30 else "")]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "\n".join(lines)
