"""Business glossary service."""

from fastapi import HTTPException

from backend.app.rag.indexer import index_all_documents
from backend.app.repositories.glossary_repo import list_glossary_rows, upsert_glossary_term


def get_glossary_items() -> dict:
    rows = list_glossary_rows()
    return {
        "items": [
            {
                "glossary_id": r[0],
                "term": r[1],
                "definition": r[2],
                "sql_formula": r[3],
                "updated_by": r[4],
                "updated_at": r[5].isoformat() if r[5] else None,
            }
            for r in rows
        ]
    }


def save_glossary_term(term: str, definition: str, sql_formula: str, updated_by: str) -> dict:
    if not term.strip() or not definition.strip() or not sql_formula.strip():
        raise HTTPException(
            status_code=400,
            detail="Vui lòng nhập đầy đủ Tên chỉ số, Định nghĩa và Công thức SQL.",
        )
    upsert_glossary_term(term.strip(), definition.strip(), sql_formula.strip(), updated_by)
    reindexed = index_all_documents()
    return {"status": "ok", "reindexed_docs": reindexed}
