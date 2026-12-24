"""Repository for query_logs table operations."""

from typing import Any

from sqlalchemy import text

from backend.app.core.db import ro_engine, rw_engine


def list_query_logs(
    *,
    limit: int = 50,
    user_email: str | None = None,
    status: str = "",
) -> list[tuple]:
    clauses: list[str] = []
    params: dict[str, Any] = {"limit": limit}

    if user_email:
        clauses.append("user_email = :user_email")
        params["user_email"] = user_email

    status_clean = status.strip()
    if status_clean:
        clauses.append("status = :status")
        params["status"] = status_clean

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query_sql = f"""
        SELECT log_id, user_email, role, session_id, question, generated_sql,
               status, estimated_rows, estimated_bytes, row_count, duration_ms,
               pii_masked, created_at
        FROM query_logs
        {where_sql}
        ORDER BY created_at DESC, log_id DESC
        LIMIT :limit
    """
    with rw_engine.connect() as conn:
        return conn.execute(text(query_sql), params).fetchall()


def fetch_health_counts() -> tuple[int, int]:
    with ro_engine.connect() as conn:
        retail_rows = conn.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*) FROM customers) +
                    (SELECT COUNT(*) FROM products) +
                    (SELECT COUNT(*) FROM inventory) +
                    (SELECT COUNT(*) FROM orders) +
                    (SELECT COUNT(*) FROM order_items)
                """
            )
        ).scalar()
        rag_docs = conn.execute(text("SELECT COUNT(*) FROM rag_documents")).scalar()
    return int(retail_rows or 0), int(rag_docs or 0)
