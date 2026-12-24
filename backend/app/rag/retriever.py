"""Hybrid RAG retriever using PostgreSQL pgvector (HNSW) + tsvector (GIN) + SQL RRF."""

from sqlalchemy import text

from backend.app.core.db import ro_engine
from backend.app.rag.embedder import embed_text, to_pgvector_str


def hybrid_retrieve(query: str, top_k_fewshot: int = 4) -> dict:
    query_clean = (query or "").strip()
    q_emb_str = to_pgvector_str(embed_text(query_clean))
    limit_k = max(1, int(top_k_fewshot))

    rrf_sql = text(
        """
        WITH vec_rank AS (
            SELECT
                doc_id,
                ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:q_emb AS vector)) AS r_vec
            FROM rag_documents
            WHERE doc_type = 'few_shot'
            ORDER BY embedding <=> CAST(:q_emb AS vector)
            LIMIT 20
        ),
        fts_rank AS (
            SELECT
                doc_id,
                ROW_NUMBER() OVER (
                    ORDER BY ts_rank_cd(content_tsv, plainto_tsquery('simple', :q)) DESC, doc_id ASC
                ) AS r_fts
            FROM rag_documents
            WHERE doc_type = 'few_shot'
              AND content_tsv @@ plainto_tsquery('simple', :q)
            ORDER BY r_fts
            LIMIT 20
        ),
        combined AS (
            SELECT
                COALESCE(v.doc_id, f.doc_id) AS doc_id,
                COALESCE(1.0 / (60.0 + v.r_vec), 0.0) + COALESCE(1.0 / (60.0 + f.r_fts), 0.0) AS rrf_score
            FROM vec_rank v
            FULL OUTER JOIN fts_rank f ON v.doc_id = f.doc_id
        )
        SELECT d.title, d.content
        FROM combined c
        JOIN rag_documents d ON d.doc_id = c.doc_id
        ORDER BY c.rrf_score DESC, d.doc_id ASC
        LIMIT :top_k
        """
    )

    with ro_engine.connect() as conn:
        schema_rows = conn.execute(
            text("SELECT title, content FROM rag_documents WHERE doc_type = 'schema' ORDER BY doc_id")
        ).fetchall()
        glossary_rows = conn.execute(
            text("SELECT title, content FROM rag_documents WHERE doc_type = 'glossary' ORDER BY doc_id")
        ).fetchall()
        fewshot_rows = conn.execute(
            rrf_sql,
            {"q_emb": q_emb_str, "q": query_clean, "top_k": limit_k},
        ).fetchall()

    few_shots = [r[1] for r in fewshot_rows]
    sources = [r[0] for r in fewshot_rows] + [
        "Schema (5 bảng)",
        f"Từ điển KPI ({len(glossary_rows)} chỉ số)",
    ]

    return {
        "schemas": [r[1] for r in schema_rows],
        "glossary": [r[1] for r in glossary_rows],
        "few_shots": few_shots,
        "sources": sources,
    }
