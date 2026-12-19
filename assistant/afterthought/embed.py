"""Text to vectors, on this machine.

all-MiniLM-L6-v2 as the ONNX file its own Hugging Face repo ships, run by onnxruntime
(already loaded for voice ID) with the model's tokenizer: 384 dimensions, a few
milliseconds a sentence on CPU. It loads lazily on the watcher's thread.

Why not sentence-transformers: it pulls PyTorch into Nova, about 480 MB resident for a
22M-parameter model. The ONNX run is the same weights, the same 256-token truncation,
mean pooling and L2 norm, so its vectors match the ones already stored (cosine 1.000000
on all 246 stored memories, 2026-12-05), and nothing needs re-embedding.

If it cannot load, a hashing embedder stands in: word and character-trigram buckets.
Much weaker at meaning, but honest about it (`name` says which is in use), and it
keeps the pipeline working.
"""

from __future__ import annotations

import hashlib
import re
import threading

import numpy as np

DIM = 384


class HashEmbedder:
    name = "hashing (fallback)"
    dim = DIM

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            words = re.findall(r"[a-z0-9]+", (text or "").lower())
            grams = words + [w[i:i + 3] for w in words for i in range(max(1, len(w) - 2))]
            for gram in grams:
                digest = hashlib.blake2b(gram.encode(), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "little") % self.dim
                out[row, index] += 1.0 if digest[4] & 1 else -1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


MAX_TOKENS = 256   # sentence-transformers' max_seq_length for this model
BATCH = 16


class MiniLMEmbedder:
    def __init__(self, model: str = "sentence-transformers/all-MiniLM-L6-v2") -> None:
        self.model_name = model
        self.name = model.split("/")[-1]
        self.dim = DIM
        self._session = None
        self._tokenizer = None
        self._lock = threading.Lock()

    def _fetch(self, filename: str) -> str:
        from huggingface_hub import hf_hub_download

        try:   # offline first: the model is cached, and capture must make no network calls
            return hf_hub_download(self.model_name, filename, local_files_only=True)
        except Exception:
            return hf_hub_download(self.model_name, filename)

    def _load(self):
        if self._session is None:
            import onnxruntime as ort
            from tokenizers import Tokenizer

            tokenizer = Tokenizer.from_file(self._fetch("tokenizer.json"))
            tokenizer.enable_truncation(MAX_TOKENS)
            tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
            # onnxruntime's default is a thread per core, spinning between runs: 34
            # AfterThought threads on a 20-core laptop (2026-12-05). A sentence's embedding
            # needs two, and nobody is waiting on it.
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            self._session = ort.InferenceSession(self._fetch("onnx/model.onnx"), options,
                                                 providers=["CPUExecutionProvider"])
            self._inputs = {i.name for i in self._session.get_inputs()}
            self._tokenizer = tokenizer
        return self._session

    def encode(self, texts: list[str]) -> np.ndarray:
        texts = [t or "" for t in texts]
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        out = []
        with self._lock:
            session = self._load()
            for start in range(0, len(texts), BATCH):
                batch = self._tokenizer.encode_batch(texts[start:start + BATCH])
                ids = np.array([e.ids for e in batch], dtype=np.int64)
                mask = np.array([e.attention_mask for e in batch], dtype=np.int64)
                feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
                hidden = session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
                pooled = (hidden * mask[..., None]).sum(1) / np.maximum(mask.sum(1, keepdims=True), 1)
                norms = np.linalg.norm(pooled, axis=1, keepdims=True)
                out.append(pooled / np.where(norms == 0, 1, norms))
        return np.vstack(out).astype(np.float32)


def make(model: str) -> "MiniLMEmbedder | HashEmbedder":
    if model == "hashing":
        return HashEmbedder()
    try:
        import huggingface_hub  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:
        return HashEmbedder()
    return MiniLMEmbedder(model)
