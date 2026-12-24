"""Feedback and RAG promotion service."""

from fastapi import HTTPException

from backend.app.repositories.feedback_repo import save_feedback_and_optional_rag
from backend.app.security.sql_guard import validate_and_sanitize_sql


def submit_feedback(
    *,
    log_id: int | None,
    question: str,
    sql: str,
    rating: int,
    promote_to_rag: bool,
    user: dict[str, str],
) -> dict:
    question_clean = question.strip()
    sql_clean = sql.strip()
    if not question_clean or not sql_clean:
        raise HTTPException(status_code=400, detail="Thiếu câu hỏi hoặc SQL để ghi nhận phản hồi.")

    should_promote = rating == 1 and promote_to_rag and user["role"] == "admin"
    sql_to_save = sql_clean
    if should_promote:
        is_safe, sanitized_sql, reason = validate_and_sanitize_sql(sql_clean)
        if not is_safe:
            raise HTTPException(status_code=400, detail=f"SQL không hợp lệ để lưu vào RAG: {reason}")
        sql_to_save = sanitized_sql

    feedback_id, rag_docs = save_feedback_and_optional_rag(
        log_id=log_id,
        user_email=user["email"],
        question=question_clean,
        sql_text=sql_to_save,
        rating=rating,
        promote_to_rag=should_promote,
    )
    return {
        "status": "ok",
        "feedback_id": feedback_id,
        "promoted_to_rag": bool(should_promote),
        "rag_docs": rag_docs,
    }
