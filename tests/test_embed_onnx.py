"""AfterThought's MiniLM runs on onnxruntime and must match the old engine.

The reference numbers were produced by sentence-transformers (PyTorch) on 2026-12-05,
before the swap. Stored memories carry vectors from that engine, so the ONNX run has to
reproduce them or every past memory silently stops matching. Skipped when the model
files aren't in the Hugging Face cache (no network calls from tests).
"""

import subprocess
import sys
import unittest

import numpy as np

from assistant.afterthought import embed

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TEXTS = ["play my liked songs on spotify", "the invoice for the client project is in downloads"]
REFERENCE = [
    [0.01314, -0.09228, 0.08121, 0.02183, -0.01317, 0.05805],
    [-0.10012, 0.06534, -0.06616, -0.09132, -0.02918, -0.00675],
]
REFERENCE_SIMILARITY = 0.00552


def _cached() -> bool:
    try:
        from huggingface_hub import hf_hub_download

        hf_hub_download(MODEL, "onnx/model.onnx", local_files_only=True)
        hf_hub_download(MODEL, "tokenizer.json", local_files_only=True)
        return True
    except Exception:
        return False


@unittest.skipUnless(_cached(), "MiniLM ONNX files not in the Hugging Face cache")
class OnnxMiniLMTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.embedder = embed.make(MODEL)

    def test_uses_the_model_not_the_fallback(self):
        self.assertIsInstance(self.embedder, embed.MiniLMEmbedder)

    def test_matches_the_sentence_transformers_vectors(self):
        vectors = self.embedder.encode(TEXTS)
        self.assertEqual(vectors.shape, (2, embed.DIM))
        self.assertEqual(vectors.dtype, np.float32)
        np.testing.assert_allclose(vectors[:, :6], REFERENCE, atol=1e-4)
        self.assertAlmostEqual(float(vectors[0] @ vectors[1]), REFERENCE_SIMILARITY, places=4)
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)

    def test_batches_and_padding_do_not_change_a_vector(self):
        alone = self.embedder.encode([TEXTS[0]])[0]
        mixed = self.embedder.encode([TEXTS[0]] + ["a much longer sentence " * 40] * 20)[0]
        np.testing.assert_allclose(alone, mixed, atol=1e-5)

    def test_empty_input(self):
        self.assertEqual(self.embedder.encode([]).shape, (0, embed.DIM))
        self.assertEqual(self.embedder.encode([""]).shape, (1, embed.DIM))

    def test_never_imports_torch(self):
        code = ("import sys; from assistant.afterthought import embed; "
                f"embed.make({MODEL!r}).encode(['hello']); "
                "print('torch' in sys.modules, 'sentence_transformers' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.split()[-2:], ["False", "False"], out.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
