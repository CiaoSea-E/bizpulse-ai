"""System health check service."""

from backend.app.core.config import GROQ_API_KEY, GROQ_MODEL, is_valid_key
from backend.app.repositories.log_repo import fetch_health_counts


def get_health_status() -> dict:
    retail_rows, rag_docs = fetch_health_counts()
    return {
        "status": "ok",
        "db_connected": True,
        "retail_rows": retail_rows,
        "rag_docs": rag_docs,
        "groq_model": GROQ_MODEL,
        "groq_ready": is_valid_key(GROQ_API_KEY),
    }
