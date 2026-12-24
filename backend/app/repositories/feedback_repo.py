"""Repository for query_feedback and promoting approved samples into rag_documents."""

import json

from sqlalchemy import text

from backend.app.core.db import rw_engine
from backend.app.rag.embedder import embed_text, to_pgvector_str


def save_feedback_and_optional_rag(
    *,
    log_id: int | None,
    user_email: str,
    question: str,
    sql_text: str,
    rating: int,
    promote_to_rag: bool,
) -> tuple[int, int]:
    with rw_engine.begin() as conn:
        fb_row = conn.execute(
            text(
                """
                INSERT INTO query_feedback (log_id, user_email, question, sql_text, rating, promoted_to_rag)
                VALUES (:log_id, :user_email, :question, :sql_text, :rating, :promoted)
                RETURNING feedback_id
                """
            ),
            {
                "log_id": log_id,
                "user_email": user_email,
                "question": question,
                "sql_text": sql_text,
                "rating": rating,
                "promoted": bool(promote_to_rag),
            },
        ).fetchone()
        feedback_id = int(fb_row[0])

        if promote_to_rag:
            content = f"Câu hỏi: {question}\nSQL chuẩn: {sql_text}"
            vec_str = to_pgvector_str(embed_text(question + "\n" + content))
            conn.execute(
                text(
                    """
                    INSERT INTO rag_documents (doc_type, title, content, metadata, embedding)
                    VALUES ('few_shot', :title, :content, CAST(:metadata AS jsonb), CAST(:embedding AS vector))
                    """
                ),
                {
                    "title": f"feedback-{feedback_id}: {question[:80]}",
                    "content": content,
                    "metadata": json.dumps(
                        {
                            "source": "user_feedback",
                            "feedback_id": feedback_id,
                            "promoted_by": user_email,
                        },
                        ensure_ascii=False,
                    ),
                    "embedding": vec_str,
                },
            )

        rag_docs = conn.execute(text("SELECT COUNT(*) FROM rag_documents")).scalar()
    return feedback_id, int(rag_docs or 0)
