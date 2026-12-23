"""Microphone in and speaker out through PipeWire's own command-line tools.

SpeechRecognition's Microphone and the Fish voice both went through PortAudio (PyAudio,
sounddevice). On Ubuntu that needs a system library this machine doesn't have, and a
build step PyAudio has no wheel for. PipeWire is already the sound server, and
`pw-record --raw` / `pw-play --raw` stream plain PCM over a pipe: nothing to install,
the default devices the GNOME sound panel shows, and a device switched mid-session is
followed by PipeWire itself rather than by Nova reopening anything.
"""

from __future__ import annotations

import shutil
import subprocess
import threading

import speech_recognition as sr


def available() -> bool:
    return bool(shutil.which("pw-record") and shutil.which("pw-play"))


# -- which microphone ----------------------------------------------------------------------
# Ubuntu's default input on this laptop was the headphone-jack "Stereo Microphone": with
# nothing plugged in it reads pure silence (RMS ~9), while the built-in "Digital
# Microphone" next to it hears the room (RMS in the hundreds even when quiet). The jack
# reports its plug state as "unknown", so the only reliable test is to listen: a quiet
# room is never digitally silent, an empty jack is.
DEAD_RMS = 30.0


def sources() -> list[dict]:
    """Capture devices as {name, nick, description, default}, from pw-dump."""
    import json

    try:
        dump = json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    default = ""
    for obj in dump:
        props = (obj.get("props") or {})
        if props.get("metadata.name") == "default":
            for entry in obj.get("metadata") or []:
                if entry.get("key") == "default.audio.source":
                    value = entry.get("value")
                    default = (value or {}).get("name", "") if isinstance(value, dict) else ""
    found = []
    for obj in dump:
        props = ((obj.get("info") or {}).get("props") or {})
        if props.get("media.class") == "Audio/Source" and props.get("node.name"):
            found.append({"name": props["node.name"], "nick": props.get("node.nick") or "",
                          "description": props.get("node.description") or "",
                          "default": props["node.name"] == default})
    return found


def level(name: str, seconds: float = 0.5) -> float:
    """RMS of a short listen on one input (nothing is kept)."""
    import numpy as np

    try:
        raw = subprocess.run(["pw-record", "--target", name, "--raw", "--rate", "16000", "--channels", "1",
                              "--format", "s16", "-"], capture_output=True, timeout=seconds + 0.6).stdout
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b""
    except OSError:
        return 0.0
    samples = np.frombuffer(raw[: len(raw) // 2 * 2], np.int16).astype(np.float32)
    samples = samples[len(samples) // 5:]          # the first moments of a fresh stream can be silent
    return float(np.sqrt((samples ** 2).mean())) if len(samples) else 0.0


def pick_source(wanted: str = "") -> tuple[str, str]:
    """(pw-record target, why). An empty target means "follow the default", which also
    follows a device switched in GNOME's sound panel mid-session.

    `wanted` is `[speech] microphone`: part of a device's name as GNOME shows it."""
    found = sources()
    if wanted:
        key = wanted.lower()
        for src in found:
            if key in src["nick"].lower() or key in src["description"].lower() or key in src["name"].lower():
                return src["name"], f"using {src['nick'] or src['description']} ([speech] microphone)"
    default = next((src for src in found if src["default"]), None)
    if default is None or level(default["name"]) >= DEAD_RMS:
        return "", ""
    live = [(level(src["name"]), src) for src in found if not src["default"]]
    live = [(rms, src) for rms, src in live if rms >= DEAD_RMS]
    if not live:
        return "", f"the default input ({default['nick'] or default['description']}) hears nothing"
    _rms, best = max(live, key=lambda pair: pair[0])
    return best["name"], (f"the default input ({default['nick'] or default['description']}) hears nothing; "
                          f"using {best['nick'] or best['description']}. Pick one for every app in "
                          f"Settings > Sound > Input")


class _PipeStream:
    """What SpeechRecognition reads from: read(frames) -> exactly frames * width bytes.

    Two things the plain pipe got wrong, both seen as "Nova is stuck":
    - While Nova talks, the listener stops reading, but pw-record doesn't stop
      recording. The pipe filled with Nova's own voice and was read back as the next
      request ("Waiting for the rest of: 'Done. The fixed Spotify command is live...'").
      discard() drops whatever is buffered, so listening resumes on live audio.
    - A pw-record that stalls (a device unplugged, PipeWire restarted) used to block
      read() forever, so the microphone thread hung silently. A read that gets nothing
      for STALL_SECONDS now raises, and the listener reopens the device.
    """

    STALL_SECONDS = 3.0

    def __init__(self, proc: subprocess.Popen, width: int) -> None:
        self.proc = proc
        self.width = width
        self._front = bytearray()      # audio handed back by unread(), read before the pipe

    def unread(self, data: bytes) -> None:
        """Put audio at the front of the stream, so the next read() returns it first.
        How the words that interrupted Nova (heard on the echo-cancelled stream) become
        the start of the request the ordinary capture then records."""
        self._front[:0] = data

    def read(self, frames: int) -> bytes:
        import select

        wanted = frames * self.width
        out = bytearray(self._front[:wanted])
        del self._front[:wanted]
        pipe = self.proc.stdout
        while len(out) < wanted:
            if pipe is None:
                raise OSError("the microphone stream is closed")
            ready, _, _ = select.select([pipe], [], [], self.STALL_SECONDS)
            if not ready:
                raise OSError(f"the microphone sent nothing for {self.STALL_SECONDS:.0f}s (pw-record stalled)")
            block = pipe.read(wanted - len(out))
            if not block:
                raise OSError("the microphone stream ended (pw-record exited)")
            out.extend(block)
        return bytes(out)

    def discard(self) -> int:
        """Drop everything already buffered, without waiting. Returns the bytes dropped."""
        import os
        import select

        pipe = self.proc.stdout
        dropped = len(self._front)
        self._front.clear()
        if pipe is None:
            return dropped
        while select.select([pipe], [], [], 0)[0]:
            block = os.read(pipe.fileno(), 65536)
            if not block:
                break
            dropped += len(block)
        return dropped

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class PipeWireMicrophone(sr.AudioSource):
    """A drop-in for sr.Microphone(sample_rate=16000): 16-bit mono from the default source."""

    def __init__(self, sample_rate: int = 16000, chunk_size: int = 1024, target: str = "") -> None:
        if not shutil.which("pw-record"):
            raise OSError("pw-record isn't installed (it ships with PipeWire)")
        self.SAMPLE_RATE = sample_rate
        self.SAMPLE_WIDTH = 2
        self.CHUNK = chunk_size
        self.target = target
        self.stream: _PipeStream | None = None

    def __enter__(self) -> "PipeWireMicrophone":
        args = ["pw-record", "--raw", "--rate", str(self.SAMPLE_RATE), "--channels", "1", "--format", "s16",
                "--latency", "40ms", "--media-role", "Communication"]
        if self.target:
            args += ["--target", self.target]
        proc = subprocess.Popen([*args, "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, bufsize=0)
        self.stream = _PipeStream(proc, self.SAMPLE_WIDTH)
        return self

    def __exit__(self, *_exc) -> None:
        if self.stream is not None:
            self.stream.close()
            self.stream = None


# -- hearing the user while Nova talks ---------------------------------------------------------
# The node an echo-cancelled copy of the microphone appears under. Never the default input:
# other apps keep the real microphone, and only Nova asks for this one by name.
EC_SOURCE = "nova_ec_source"

_EC_CONF = """\
# Written by Nova (linux/nova_linux/audio.py) each time it starts. A private PipeWire
# filter: the microphone with whatever the speakers are playing subtracted from it.
context.properties = {{ log.level = 0 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt args = {{ }} flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-echo-cancel
        args = {{
            monitor.mode = true
            library.name = aec/libspa-aec-webrtc
            capture.props = {{ node.name = "nova_ec.capture"{target} }}
            source.props = {{
                node.name = "{source}"
                node.description = "Nova microphone (echo cancelled)"
                priority.session = 1
                priority.driver = 1
            }}
            aec.args = {{
                webrtc.gain_control = false
                webrtc.extended_filter = true
                webrtc.noise_suppression = true
                webrtc.high_pass_filter = true
            }}
        }}
    }}
]
"""


class EchoCancelledMicrophone:
    """A second microphone stream with the speakers' sound removed, for hearing the user
    over Nova's own voice.

    PipeWire ships WebRTC's echo canceller as a module. It runs here in a PipeWire
    process of Nova's own (`pipewire -c <this config>`), so nothing is installed, no
    system setting changes, the default microphone stays what it was, and the filter is
    gone when Nova exits. `monitor.mode` takes the reference from the default output's
    monitor, so everything the laptop plays is subtracted, not only Nova's voice.

    Measured on this laptop's built-in speaker and microphone (2026-11-13), playing
    Nova's cached lines: the raw microphone heard them at RMS 196-240 and the speech
    detector called 11-29% of those frames speech; this stream heard RMS 3-5 (35 dB
    less, below the room's own noise) and the detector called none. With the module's
    noise suppression off the reduction was only 10-15 dB, so it stays on.

    That suppression is also why this stream is only listened to while Nova talks. It
    changes how a voice sounds, and the voiceprint was enrolled on the plain microphone;
    ordinary listening stays on the plain stream so the owner check is unaffected.
    """

    WIDTH = 2

    def __init__(self, target: str = "", rate: int = 16000) -> None:
        self.target = target
        self.rate = rate
        self._filter: subprocess.Popen | None = None
        self._stream: _PipeStream | None = None

    @staticmethod
    def supported() -> bool:
        import glob

        return bool(shutil.which("pipewire") and shutil.which("pw-record")
                    and glob.glob("/usr/lib/*/spa-0.2/aec/libspa-aec-webrtc.so"))

    def _conf_path(self) -> str:
        import os

        folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "nova")
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, "echo-cancel.conf")

    def start(self, timeout: float = 4.0) -> bool:
        """True once the cancelled stream is open. False leaves Nova as it was: half-duplex."""
        import time

        if not self.supported():
            return False
        path = self._conf_path()
        # A filter left by a Nova that was killed rather than stopped. The config path is
        # Nova's own, so this can only match that process.
        subprocess.run(["pkill", "-f", f"pipewire -c {path}"], capture_output=True)
        target = f' target.object = "{self.target}"' if self.target else ""
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(_EC_CONF.format(target=target, source=EC_SOURCE))
        self._filter = subprocess.Popen(["pipewire", "-c", path], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._filter.poll() is not None:
                return False
            if any(src["name"] == EC_SOURCE for src in sources()):
                break
            time.sleep(0.2)
        else:
            self.close()
            return False
        proc = subprocess.Popen(
            ["pw-record", "--raw", "--rate", str(self.rate), "--channels", "1", "--format", "s16",
             "--latency", "40ms", "--media-role", "Communication", "--target", EC_SOURCE, "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, bufsize=0)
        self._stream = _PipeStream(proc, self.WIDTH)
        return True

    def read(self, frames: int) -> bytes:
        if self._stream is None:
            raise OSError("the echo-cancelled stream is closed")
        return self._stream.read(frames)

    def discard(self) -> int:
        return self._stream.discard() if self._stream is not None else 0

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        if self._filter is not None:
            try:
                self._filter.terminate()
                self._filter.wait(timeout=2)
            except Exception:
                try:
                    self._filter.kill()
                except Exception:
                    pass
            self._filter = None


class PcmPlayer:
    """16-bit PCM to the default speaker, through one pw-play kept open across lines.

    Starting pw-play costs about 0.3 s, too much to pay per sentence. But a pipe holds
    ~0.7 s of audio, so "finished writing" is not "finished playing", and the half-duplex
    microphone must not open while the tail of a line is still coming out of the speaker.
    So each line is timed: begin() marks its start, wait_played() sleeps until the bytes
    written have had time to play, and stop() kills the player for an instant cut-off.
    """

    LATENCY = 0.12   # what pw-play itself adds after the last byte, measured here

    def __init__(self, rate: int, channels: int = 1) -> None:
        self.rate = rate
        self.channels = channels
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._end = 0.0

    def begin(self) -> None:
        self._end = 0.0

    def wait_played(self, interrupt: threading.Event | None = None) -> None:
        import time

        if not self._end:
            return
        end = self._end + self.LATENCY
        while time.monotonic() < end:
            if interrupt is not None and interrupt.is_set():
                self.stop()
                return
            time.sleep(0.03)

    def _ensure(self) -> subprocess.Popen:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._proc = subprocess.Popen(
                    ["pw-play", "--raw", "--rate", str(self.rate), "--channels", str(self.channels),
                     "--format", "s16", "--media-role", "Assistant", "--latency", "60ms", "-"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
            return self._proc

    def write(self, data: bytes) -> None:
        import time

        proc = self._ensure()
        if proc.stdin is None:
            raise OSError("no speaker")
        proc.stdin.write(data)
        # When the last byte will have played. Counted per write from max(now, end), not
        # from the first write: if synthesis falls behind and the speaker runs dry, the
        # audio after the gap ends later than a straight sum of durations says, and the
        # microphone opened onto the tail of Nova's own sentence.
        self._end = max(time.monotonic(), self._end) + len(data) / float(self.rate * self.channels * 2)

    def drain(self) -> None:
        """Finish what has been written: close the pipe and wait for pw-play to play it out."""
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=60)
        except Exception:
            proc.kill()

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass


# -- what audio/ asks for ---------------------------------------------------------------------
def open_microphone(wanted: str = "", note=None) -> sr.AudioSource:
    """16 kHz mono from PipeWire (sr.Microphone needs PyAudio and PortAudio), skipping a
    default input that hears nothing (an empty headphone jack)."""
    if not available():
        return sr.Microphone(sample_rate=16000)
    target, why = pick_source(wanted)
    if why and note:
        note(why)
    return PipeWireMicrophone(sample_rate=16000, target=target)


def open_monitor(source: sr.AudioSource) -> EchoCancelledMicrophone | None:
    """The echo-cancelled stream beside a PipeWire microphone (not started), for talking
    over Nova; None for any other microphone."""
    return EchoCancelledMicrophone(target=source.target) if hasattr(source, "target") else None


def open_output(rate: int, channels: int):
    """A sound card to write PCM into: (stream, write, owner). write is None if none."""
    if not available():
        return None, None, None
    player = PcmPlayer(rate, channels)
    return player, player.write, player


def close_output(stream, owner) -> None:
    if stream is not None:
        stream.stop()
