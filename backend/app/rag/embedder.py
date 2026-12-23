import hashlib
import math
import re

VECTOR_DIM = 768


def embed_text(text: str) -> list[float]:
    vec = [0.0] * VECTOR_DIM
    words = re.findall(r"\w+", (text or "").lower())
    features: list[str] = []
    for w in words:
        features.append(w)
        if len(w) >= 3:
            for i in range(len(w) - 2):
                features.append(w[i : i + 3])

    for tok in features:
        h = hashlib.md5(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "little") % VECTOR_DIM
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [x / norm for x in vec]


def to_pgvector_str(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
