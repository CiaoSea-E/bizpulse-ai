from contextlib import asynccontextmanager
import json
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text

from backend.app.agents.graph import clear_session, run_phase_a, run_phase_b
from backend.app.core.config import GROQ_API_KEY, GROQ_MODEL, PROJECT_ROOT, is_valid_key
from backend.app.core.db import init_system_tables, ro_engine, rw_engine
from backend.app.rag.embedder import embed_text, to_pgvector_str
from backend.app.rag.indexer import index_all_documents
from backend.app.security.auth import (
    create_access_token,
    get_current_user,
    require_admin,
    verify_password,
)
from backend.app.security.sql_guard import validate_and_sanitize_sql


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_system_tables()
    yield


app = FastAPI(title="BizPulse-AI API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = PROJECT_ROOT / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    session_id: str = "default"
    message: str


class ApproveRequest(BaseModel):
    approval_id: str
    sql: str
    approved: bool = True


class GlossaryCreateRequest(BaseModel):
    term: str
    definition: str
    sql_formula: str


class FeedbackRequest(BaseModel):
    log_id: int | None = None
    question: str
    sql: str
    rating: Literal[-1, 1]
    promote_to_rag: bool = False


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/api/health")
def health_check():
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

    return {
        "status": "ok",
        "db_connected": True,
        "retail_rows": int(retail_rows or 0),
        "rag_docs": int(rag_docs or 0),
        "groq_model": GROQ_MODEL,
        "groq_ready": is_valid_key(GROQ_API_KEY),
    }


@app.post("/api/auth/login")
def login_endpoint(req: LoginRequest):
    email_input = req.email.strip().lower()
    if not email_input or not req.password:
        raise HTTPException(status_code=400, detail="Vui lòng nhập đầy đủ email và mật khẩu.")

    with rw_engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT email, full_name, password_hash, role
                FROM users
                WHERE LOWER(email) = :email
                """
            ),
            {"email": email_input},
        ).fetchone()

    if not row or not verify_password(req.password, row[2]):
        raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không đúng.")

    user_email, full_name, _, role = row
    token = create_access_token(
        email=user_email,
        role=role,
        full_name=full_name or user_email,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "email": user_email,
            "full_name": full_name or user_email,
            "role": role,
        },
    }


@app.get("/api/auth/me")
def auth_me_endpoint(user: dict[str, str] = Depends(get_current_user)):
    return {
        "email": user["email"],
        "full_name": user.get("full_name", ""),
        "role": user["role"],
    }


@app.post("/api/chat")
def chat_endpoint(
    req: ChatRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Câu hỏi không được để trống.")
    try:
        return run_phase_a(
            session_id=req.session_id,
            message=req.message.strip(),
            role=user["role"],
            user_email=user["email"],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý AI Agent: {e}") from e


@app.post("/api/approve")
def approve_endpoint(
    req: ApproveRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    try:
        return run_phase_b(
            approval_id=req.approval_id,
            sql=req.sql,
            role=user["role"],
            approved=req.approved,
            user_email=user["email"],
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi thực thi SQL: {e}") from e


@app.get("/api/logs")
def get_logs(
    limit: int = Query(default=50, ge=1, le=200),
    status: str = Query(default=""),
    user: dict[str, str] = Depends(get_current_user),
):
    clauses: list[str] = []
    params: dict = {"limit": limit}

    if user["role"] != "admin":
        clauses.append("user_email = :user_email")
        params["user_email"] = user["email"]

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
        rows = conn.execute(text(query_sql), params).fetchall()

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


@app.post("/api/feedback")
def create_feedback(
    req: FeedbackRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    question_clean = req.question.strip()
    sql_clean = req.sql.strip()
    if not question_clean or not sql_clean:
        raise HTTPException(status_code=400, detail="Thiếu câu hỏi hoặc SQL để ghi nhận phản hồi.")

    should_promote = req.rating == 1 and req.promote_to_rag and user["role"] == "admin"
    sanitized_sql = sql_clean
    if should_promote:
        is_safe, sanitized_sql, reason = validate_and_sanitize_sql(sql_clean)
        if not is_safe:
            raise HTTPException(status_code=400, detail=f"SQL không hợp lệ để lưu vào RAG: {reason}")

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
                "log_id": req.log_id,
                "user_email": user["email"],
                "question": question_clean,
                "sql_text": sanitized_sql if should_promote else sql_clean,
                "rating": req.rating,
                "promoted": bool(should_promote),
            },
        ).fetchone()
        feedback_id = int(fb_row[0])

        if should_promote:
            content = f"Câu hỏi: {question_clean}\nSQL chuẩn: {sanitized_sql}"
            vec_str = to_pgvector_str(embed_text(question_clean + "\n" + content))
            conn.execute(
                text(
                    """
                    INSERT INTO rag_documents (doc_type, title, content, metadata, embedding)
                    VALUES ('few_shot', :title, :content, CAST(:metadata AS jsonb), CAST(:embedding AS vector))
                    """
                ),
                {
                    "title": f"feedback-{feedback_id}: {question_clean[:80]}",
                    "content": content,
                    "metadata": json.dumps(
                        {
                            "source": "user_feedback",
                            "feedback_id": feedback_id,
                            "promoted_by": user["email"],
                        },
                        ensure_ascii=False,
                    ),
                    "embedding": vec_str,
                },
            )

        rag_docs = conn.execute(text("SELECT COUNT(*) FROM rag_documents")).scalar()

    return {
        "status": "ok",
        "feedback_id": feedback_id,
        "promoted_to_rag": bool(should_promote),
        "rag_docs": int(rag_docs or 0),
    }


@app.get("/api/glossary")
def get_glossary():
    with ro_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT glossary_id, term, definition, sql_formula, updated_by, updated_at "
                "FROM business_glossary ORDER BY glossary_id"
            )
        ).fetchall()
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


@app.post("/api/glossary")
def create_glossary(
    req: GlossaryCreateRequest,
    admin: dict[str, str] = Depends(require_admin),
):
    if not req.term.strip() or not req.definition.strip() or not req.sql_formula.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập đầy đủ Tên chỉ số, Định nghĩa và Công thức SQL.")

    with rw_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO business_glossary (term, definition, sql_formula, updated_by)
                VALUES (:term, :definition, :sql_formula, :updated_by)
                ON CONFLICT (term) DO UPDATE SET
                    definition = EXCLUDED.definition,
                    sql_formula = EXCLUDED.sql_formula,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {
                "term": req.term.strip(),
                "definition": req.definition.strip(),
                "sql_formula": req.sql_formula.strip(),
                "updated_by": admin["email"],
            },
        )
    reindexed = index_all_documents()
    return {"status": "ok", "reindexed_docs": reindexed}


@app.delete("/api/session/{session_id}")
def reset_session(
    session_id: str,
    user: dict[str, str] = Depends(get_current_user),
):
    clear_session(session_id)
    return {"status": "cleared", "session_id": session_id}
