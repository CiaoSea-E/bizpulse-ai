"""768-dim embedding generator: Gemini embedding with deterministic hashing fallback."""

import hashlib
import logging
import math
import re
from functools import lru_cache

from backend.app.core.config import GEMINI_API_KEY, GEMINI_EMBEDDING_MODEL, is_valid_key

logger = logging.getLogger(__name__)

VECTOR_DIM = 768

_warned_fallback = False


def _hash_embed(text: str) -> list[float]:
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


def _gemini_embed(text: str) -> list[float] | None:
    global _warned_fallback
    if not is_valid_key(GEMINI_API_KEY):
        if not _warned_fallback:
            logger.warning(
                "GEMINI_API_KEY is missing/placeholder; using deterministic 768-dim feature hashing fallback."
            )
            _warned_fallback = True
        return None
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        client = genai.Client(api_key=GEMINI_API_KEY)
        resp = client.models.embed_content(
            model=GEMINI_EMBEDDING_MODEL,
            contents=text,
            config=types.EmbedContentConfig(output_dimensionality=VECTOR_DIM),
        )
        values = [float(x) for x in resp.embeddings[0].values] if resp.embeddings else []
        if len(values) != VECTOR_DIM:
            raise ValueError(f"Expected {VECTOR_DIM} dims, got {len(values)}")
        norm = math.sqrt(sum(x * x for x in values))
        if norm > 0.0:
            values = [x / norm for x in values]
        return values
    except Exception as exc:
        logger.warning(
            "Gemini embedding (%s) failed (%s); falling back to deterministic 768-dim feature hashing.",
            GEMINI_EMBEDDING_MODEL,
            exc,
        )
        return None


@lru_cache(maxsize=512)
def _cached_embed(normalized_text: str) -> tuple[float, ...]:
    vec = _gemini_embed(normalized_text)
    if vec is None:
        vec = _hash_embed(normalized_text)
    return tuple(vec)


def embed_text(text: str) -> list[float]:
    return list(_cached_embed((text or "").strip()))


def to_pgvector_str(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
