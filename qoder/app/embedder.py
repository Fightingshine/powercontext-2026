"""Local embedding layer: bge-small-zh ONNX with a deterministic fallback."""

from __future__ import annotations

import hashlib
import math
import re
import threading
from pathlib import Path

import numpy as np

from .config import EMBED_DIM, MODEL_DIR

_RE_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_+\-.]{0,24}")
_RE_CJK = re.compile(r"[\u4e00-\u9fff]")


class HashEmbedder:
    """Feature hashing fallback used only when the ONNX model is unavailable."""

    mode = "hash-512"

    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim

    def _tokens(self, text: str) -> list[str]:
        tokens: list[str] = [w.lower() for w in _RE_WORD.findall(text)]
        cjk = "".join(_RE_CJK.findall(text))
        for size in (1, 2, 3):
            tokens.extend(cjk[i : i + size] for i in range(len(cjk) - size + 1))
        return tokens

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vector = np.zeros(self.dim, dtype=np.float32)
            for token in self._tokens(text):
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if digest[4] & 1 else -1.0
                vector[index] += sign
            norm = float(np.linalg.norm(vector))
            if norm > 0:
                vector /= norm
            out.append(vector.tolist())
        return out


class BGEEmbedder:
    """bge-small-zh-v1.5 exported to ONNX, CLS pooling + L2 normalisation."""

    mode = "bge-small-zh-onnx"

    def __init__(self, model_dir: Path = MODEL_DIR) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_file = _pick_model_file(model_dir)
        tokenizer_file = model_dir / "tokenizer.json"
        if model_file is None or not tokenizer_file.exists():
            raise FileNotFoundError(f"embedding model not found under {model_dir}")

        self.model_dir = model_dir
        self.tokenizer = Tokenizer.from_file(str(tokenizer_file))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.log_severity_level = 3
        self.session = ort.InferenceSession(
            str(model_file), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._input_names = {item.name for item in self.session.get_inputs()}
        self._lock = threading.Lock()
        self.dim = EMBED_DIM
        self.model_file = model_file

    def _batch(self, texts: list[str]) -> list[list[float]]:
        encodings = self.tokenizer.encode_batch(texts)
        feed = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array(
                [e.attention_mask for e in encodings], dtype=np.int64
            ),
            "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
        }
        feed = {name: value for name, value in feed.items() if name in self._input_names}
        hidden = self.session.run(None, feed)[0]
        pooled = hidden[:, 0, :]
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (pooled / norms).astype(np.float32).tolist()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        with self._lock:
            for start in range(0, len(texts), 16):
                vectors.extend(self._batch(texts[start : start + 16]))
        return vectors


def _pick_model_file(model_dir: Path) -> Path | None:
    for name in ("model_quantized.onnx", "model.onnx", "model_fp16.onnx"):
        candidate = model_dir / name
        if candidate.exists() and candidate.stat().st_size > 1_000_000:
            return candidate
    return None


_EMBEDDER: BGEEmbedder | HashEmbedder | None = None
_LOCK = threading.Lock()


def get_embedder() -> BGEEmbedder | HashEmbedder:
    global _EMBEDDER
    with _LOCK:
        if _EMBEDDER is None:
            try:
                _EMBEDDER = BGEEmbedder()
            except Exception as exc:  # model missing or broken -> keep demo runnable
                from .evidence import log

                log("embedder", "ONNX 模型不可用，已切换哈希向量", {"error": str(exc)})
                _EMBEDDER = HashEmbedder()
        return _EMBEDDER


def embedder_status() -> dict[str, object]:
    embedder = get_embedder()
    return {
        "mode": embedder.mode,
        "dimension": EMBED_DIM,
        "model_dir": str(MODEL_DIR),
        "local_only": True,
    }


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
