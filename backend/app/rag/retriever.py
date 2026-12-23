import re
from sqlalchemy import text
from backend.app.core.db import ro_engine
from backend.app.rag.embedder import embed_text, to_pgvector_str


def _tokenize(s: str) -> set[str]:
    return set(re.findall(r"\w+", (s or "").lower()))


def hybrid_retrieve(query: str, top_k_fewshot: int = 4) -> dict:
    q_emb_str = to_pgvector_str(embed_text(query))
    q_tokens = _tokenize(query)

    with ro_engine.connect() as conn:
        schema_rows = conn.execute(
            text("SELECT title, content FROM rag_documents WHERE doc_type = 'schema' ORDER BY doc_id")
        ).fetchall()
        glossary_rows = conn.execute(
            text("SELECT title, content FROM rag_documents WHERE doc_type = 'glossary' ORDER BY doc_id")
        ).fetchall()

        vec_rows = conn.execute(
            text(
                """
                SELECT doc_id, title, content
                FROM rag_documents
                WHERE doc_type = 'few_shot'
                ORDER BY embedding <=> CAST(:q_emb AS vector)
                LIMIT 8
                """
            ),
            {"q_emb": q_emb_str},
        ).fetchall()

        all_fs_rows = conn.execute(
            text("SELECT doc_id, title, content FROM rag_documents WHERE doc_type = 'few_shot' ORDER BY doc_id")
        ).fetchall()

    rrf_scores: dict[int, float] = {}
    doc_map: dict[int, tuple[str, str]] = {}

    for rank, (doc_id, title, content) in enumerate(vec_rows, start=1):
        doc_map[doc_id] = (title, content)
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (60 + rank)

    kw_scored = []
    for doc_id, title, content in all_fs_rows:
        doc_map[doc_id] = (title, content)
        overlap = len(q_tokens & _tokenize(content))
        kw_scored.append((overlap, doc_id))

    kw_scored.sort(key=lambda x: (-x[0], x[1]))
    for rank, (_, doc_id) in enumerate(kw_scored, start=1):
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (60 + rank)

    ranked_ids = sorted(rrf_scores.keys(), key=lambda d: -rrf_scores[d])[:top_k_fewshot]

    few_shots = [doc_map[d][1] for d in ranked_ids]
    sources = [doc_map[d][0] for d in ranked_ids] + [
        "Schema (5 bảng)",
        f"Từ điển KPI ({len(glossary_rows)} chỉ số)",
    ]

    return {
        "schemas": [r[1] for r in schema_rows],
        "glossary": [r[1] for r in glossary_rows],
        "few_shots": few_shots,
        "sources": sources,
    }
