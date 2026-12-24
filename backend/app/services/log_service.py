"""Query log service."""

from backend.app.repositories.log_repo import list_query_logs


def get_query_log_items(limit: int, status: str, user: dict[str, str]) -> dict:
    email_filter = None if user["role"] == "admin" else user["email"]
    rows = list_query_logs(limit=limit, user_email=email_filter, status=status)
    return {
        "items": [
            {
                "log_id": r[0],
                "user_email": r[1],
                "role": r[2],
                "session_id": r[3],
                "question": r[4],
                "generated_sql": r[5],
                "status": r[6],
                "estimated_rows": r[7],
                "estimated_bytes": r[8],
                "row_count": r[9],
                "duration_ms": r[10],
                "pii_masked": r[11],
                "created_at": r[12].isoformat() if r[12] else None,
            }
            for r in rows
        ]
    }
