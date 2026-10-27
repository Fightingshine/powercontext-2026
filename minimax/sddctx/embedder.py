"""本地哈希向量：把中文与英文标识符映射成固定维度的稠密向量。

刻意不依赖任何在线 embedding 服务，原因有二：

1. 干净环境里只��要 ``pip install pylibseekdb`` 就能跑通检索；
2. 向量必须可复现——同一段文本在任何机器上都得到同一个向量，
   评审重跑导入与检索时结果一致。

算法：英文/代码标识符按单词切分，中文按 1/2/3-gram 切分，
再用 blake2b 做特征哈希并做 L2 归一化。
"""

from __future__ import annotations

import hashlib
import math
import re

from .config import EMBED_DIM

_RE_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,47}")
_RE_CJK = re.compile(r"[一-鿿]")


class HashEmbedder:
    """确定性的本地哈希向量器。"""

    mode = "hash-256"

    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim

    def tokens(self, text: str) -> list[str]:
        """把文本切成检索用词元。"""
        lowered = (text or "").lower()
        tokens = [word for word in _RE_IDENT.findall(lowered)]
        cjk = "".join(_RE_CJK.findall(lowered))
        for size in (1, 2, 3):
            tokens.extend(cjk[index : index + size] for index in range(len(cjk) - size + 1))
        return tokens

    def embed(self, texts: list[str]) -> list[list[float]]:
        """返回归一化后的稠密向量列表。"""
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dim
            for token in self.tokens(text):
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if digest[4] & 1 else -1.0
                vector[index] += sign
            norm = math.sqrt(sum(value * value for value in vector))
            if norm > 0:
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


def to_sql_vector(vector: list[float]) -> str:
    """把向量渲染成 seekdb 的 VECTOR 字面量。"""
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"


_EMBEDDER: HashEmbedder | None = None


def get_embedder() -> HashEmbedder:
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = HashEmbedder()
    return _EMBEDDER
