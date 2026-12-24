import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text

from backend.app.core.config import DATABASE_URL, PROJECT_ROOT, READ_ONLY_DATABASE_URL, SEED_DEMO_ACCOUNTS

ANALYST_ACCESS_SQL = PROJECT_ROOT / "database" / "analyst_access.sql"
MAX_RESULT_ROWS = 500


def _to_psycopg2_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


rw_engine = create_engine(_to_psycopg2_url(DATABASE_URL), pool_pre_ping=True)
ro_engine = create_engine(_to_psycopg2_url(READ_ONLY_DATABASE_URL), pool_pre_ping=True)


def serialize_value(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def init_system_tables() -> None:
    """Create system tables safely (IF NOT EXISTS), revoke readonly access to users, and seed demo accounts."""
    from backend.app.security.auth import hash_password

    with rw_engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id SERIAL PRIMARY KEY,
                    email VARCHAR(120) UNIQUE NOT NULL,
                    full_name VARCHAR(120),
                    password_hash TEXT NOT NULL,
                    role VARCHAR(20) NOT NULL CHECK (role IN ('analyst', 'admin')),
                    created_at TIMESTAMP DEFAULT NOW()
                );
                """
            )
        )
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bizpulse_readonly') THEN
                        REVOKE ALL ON TABLE users FROM bizpulse_readonly;
                    END IF;
                END
                $$;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS query_logs (
                    log_id SERIAL PRIMARY KEY,
                    user_email VARCHAR(120),
                    role VARCHAR(20),
                    session_id VARCHAR(64),
                    question TEXT NOT NULL,
                    generated_sql TEXT,
                    status VARCHAR(30),
                    estimated_rows INT DEFAULT 0,
                    estimated_bytes INT DEFAULT 0,
                    row_count INT DEFAULT 0,
                    duration_ms INT DEFAULT 0,
                    pii_masked BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT NOW()
                );
                """
            )
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS idx_query_logs_user_email ON query_logs(user_email);")
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS idx_query_logs_created_at ON query_logs(created_at DESC);")
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS query_feedback (
                    feedback_id SERIAL PRIMARY KEY,
                    log_id INT REFERENCES query_logs(log_id) ON DELETE SET NULL,
                    user_email VARCHAR(120),
                    question TEXT NOT NULL,
                    sql_text TEXT NOT NULL,
                    rating SMALLINT CHECK (rating IN (-1, 1)),
                    promoted_to_rag BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT NOW()
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS app_sessions (
                    session_id VARCHAR(128) PRIMARY KEY,
                    messages JSONB NOT NULL DEFAULT '[]'::jsonb,
                    expires_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS idx_app_sessions_expires_at ON app_sessions(expires_at);")
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS app_pending_approvals (
                    approval_id VARCHAR(128) PRIMARY KEY,
                    payload JSONB NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_app_pending_approvals_expires_at "
                "ON app_pending_approvals(expires_at);"
            )
        )
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bizpulse_readonly') THEN
                        REVOKE ALL ON TABLE app_sessions, app_pending_approvals FROM bizpulse_readonly;
                    END IF;
                END
                $$;
                """
            )
        )

        # Analyst chỉ đọc PII qua view đã che; khóa tránh nhiều worker cùng chạy DDL
        conn.execute(text("SELECT pg_advisory_xact_lock(20261224)"))
        conn.exec_driver_sql(ANALYST_ACCESS_SQL.read_text(encoding="utf-8"))

        if not SEED_DEMO_ACCOUNTS:
            return

        demo_accounts = [
            ("analyst@bizpulse.vn", "Chuyên viên Phân tích", hash_password("analyst123"), "analyst"),
            ("admin@bizpulse.vn", "Quản trị viên Hệ thống", hash_password("admin123"), "admin"),
        ]
        for email, full_name, password_hash, role in demo_accounts:
            conn.execute(
                text(
                    """
                    INSERT INTO users (email, full_name, password_hash, role)
                    VALUES (:email, :full_name, :password_hash, :role)
                    ON CONFLICT (email) DO NOTHING
                    """
                ),
                {
                    "email": email,
                    "full_name": full_name,
                    "password_hash": password_hash,
                    "role": role,
                },
            )


def insert_query_log(
    *,
    user_email: str,
    role: str,
    session_id: str,
    question: str,
    generated_sql: str = "",
    status: str = "",
    estimated_rows: int = 0,
    estimated_bytes: int = 0,
    row_count: int = 0,
    duration_ms: int = 0,
    pii_masked: bool = False,
) -> int | None:
    try:
        with rw_engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    INSERT INTO query_logs (
                        user_email, role, session_id, question, generated_sql,
                        status, estimated_rows, estimated_bytes, row_count,
                        duration_ms, pii_masked
                    )
                    VALUES (
                        :user_email, :role, :session_id, :question, :generated_sql,
                        :status, :estimated_rows, :estimated_bytes, :row_count,
                        :duration_ms, :pii_masked
                    )
                    RETURNING log_id
                    """
                ),
                {
                    "user_email": user_email,
                    "role": role,
                    "session_id": session_id[:64],
                    "question": question,
                    "generated_sql": generated_sql,
                    "status": status[:30],
                    "estimated_rows": int(estimated_rows or 0),
                    "estimated_bytes": int(estimated_bytes or 0),
                    "row_count": int(row_count or 0),
                    "duration_ms": int(duration_ms or 0),
                    "pii_masked": bool(pii_masked),
                },
            ).fetchone()
            return int(row[0]) if row else None
    except Exception:
        return None


def _apply_role(conn, role: str) -> None:
    """Scope the current transaction to what `role` may read. Anything but admin gets masked data."""
    if role.strip().lower() == "admin":
        return
    conn.execute(text("SET LOCAL ROLE bizpulse_analyst"))
    conn.execute(text("SET LOCAL search_path = analyst_safe, public"))


def run_explain(sql: str, role: str = "analyst") -> dict[str, Any]:
    try:
        with ro_engine.begin() as conn:
            _apply_role(conn, role)
            result = conn.execute(text(f"EXPLAIN (FORMAT JSON) {sql}"))
            raw = result.scalar()
            plan_json = json.loads(raw) if isinstance(raw, str) else raw
            plan = plan_json[0]["Plan"]
            estimated_rows = int(plan.get("Plan Rows", 0))
            plan_width = int(plan.get("Plan Width", 0))
            total_cost = float(plan.get("Total Cost", 0.0))
            estimated_bytes = max(0, estimated_rows * plan_width)
            return {
                "ok": True,
                "estimated_rows": estimated_rows,
                "plan_width": plan_width,
                "estimated_bytes": estimated_bytes,
                "total_cost": total_cost,
                "error": "",
            }
    except Exception as e:
        return {
            "ok": False,
            "estimated_rows": 0,
            "plan_width": 0,
            "estimated_bytes": 0,
            "total_cost": 0.0,
            "error": str(e),
        }


def execute_readonly_query(sql: str, role: str = "analyst") -> tuple[list[str], list[dict]]:
    with ro_engine.begin() as conn:
        _apply_role(conn, role)
        conn.execute(text("SET LOCAL statement_timeout = '10000';"))
        result = conn.execute(text(sql))
        cols = list(result.keys())
        rows = [
            {col: serialize_value(val) for col, val in zip(cols, row)}
            for row in result.fetchmany(MAX_RESULT_ROWS)
        ]
        return (cols, rows)
