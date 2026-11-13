"""Is someone speaking right now? A frame-by-frame answer, for interrupting Nova.

The microphone's ordinary start-of-speech test is loudness, which cannot tell a voice
from a door or from the remains of Nova's own sentence. Cutting Nova off needs a test
that only speech passes, so this runs Silero VAD one 32 ms frame at a time. The model is
the one faster-whisper already ships and loads for its own filter (`silero_vad_v6.onnx`),
on onnxruntime, which the voiceprint already uses: nothing new to install.

`SpeechRun` turns the per-frame probabilities into one decision: speech has gone on long
enough to be a person talking rather than a cough.
"""

from __future__ import annotations

import numpy as np

RATE = 16000
FRAME = 512           # samples the model takes per step: 32 ms at 16 kHz
CONTEXT = 64          # samples of the previous frame it wants in front of each one
FRAME_MS = 1000 * FRAME // RATE


class StreamVad:
    """probability(frame) -> 0..1 that this 32 ms of 16-bit mono audio is speech."""

    def __init__(self) -> None:
        import os

        import faster_whisper
        import onnxruntime

        path = os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")
        options = onnxruntime.SessionOptions()
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1
        options.log_severity_level = 4
        self._session = onnxruntime.InferenceSession(path, sess_options=options,
                                                     providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), np.float32)
        self._c = np.zeros((1, 1, 128), np.float32)
        self._context = np.zeros(CONTEXT, np.float32)

    def probability(self, pcm: bytes) -> float:
        samples = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        if len(samples) != FRAME:
            raise ValueError(f"a frame is {FRAME} samples, got {len(samples)}")
        batch = np.concatenate([self._context, samples])[None]
        probs, self._h, self._c = self._session.run(None, {"input": batch, "h": self._h, "c": self._c})
        self._context = samples[-CONTEXT:]
        return float(probs[0])


def rms(pcm: bytes) -> float:
    samples = np.frombuffer(pcm, np.int16).astype(np.float32)
    return float(np.sqrt((samples ** 2).mean())) if len(samples) else 0.0


class SpeechRun:
    """Counts sustained speech. `hear()` returns True once it has lasted `needed_ms`.

    A frame counts when the model calls it speech *and* it is loud enough to be someone
    at the laptop. A frame that doesn't count takes two off the run rather than zeroing
    it, because real speech has 30 ms gaps between syllables, while a click or a cough
    is over before the run gets anywhere.
    """

    def __init__(self, needed_ms: int = 250, threshold: float = 0.6, min_rms: float = 80.0) -> None:
        self.needed = max(1, round(needed_ms / FRAME_MS))
        self.threshold = threshold
        self.min_rms = min_rms
        self.run = 0

    def reset(self) -> None:
        self.run = 0

    def hear(self, probability: float, level: float) -> bool:
        if probability >= self.threshold and level >= self.min_rms:
            self.run += 1
        else:
            self.run = max(0, self.run - 2)
        return self.run >= self.needed
