"""Security regressions: PII isolation, approval ownership, row limits, JWT secret and login limits."""

import sys
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.agents import nodes, workflow  # noqa: E402
from backend.app.agents.graph import ApprovalNotFoundError, clear_session, run_phase_b  # noqa: E402
from backend.app.core.config import INSECURE_JWT_SECRETS, resolve_jwt_secret  # noqa: E402
from backend.app.core.db import execute_readonly_query, init_system_tables, rw_engine  # noqa: E402
from backend.app.core.state_store import append_session_turn, get_approval, get_session, save_approval  # noqa: E402
from backend.app.security import rate_limit  # noqa: E402
from backend.app.security.sql_guard import reads_customer_pii, validate_and_sanitize_sql  # noqa: E402

NAME, EMAIL, PHONE = "Nguyễn Thị Kiểm Thử", "kiemthu.pii@example.com", "0987654321"
OWNER, OTHER = "owner@bizpulse.vn", "other@bizpulse.vn"


@pytest.fixture(autouse=True, scope="module")
def _customer():
    init_system_tables()
    with rw_engine.begin() as conn:
        customer_id = conn.execute(
            text(
                "INSERT INTO customers (full_name, email, phone, segment, city) "
                "VALUES (:n, :e, :p, 'VIP', 'Hà Nội') RETURNING customer_id"
            ),
            {"n": NAME, "e": EMAIL, "p": PHONE},
        ).scalar()
    yield customer_id
    with rw_engine.begin() as conn:
        conn.execute(text("DELETE FROM customers WHERE customer_id = :id"), {"id": customer_id})


@pytest.fixture(autouse=True)
def _no_llm(monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("LLM disabled in tests")

    monkeypatch.setattr(nodes, "call_llm", fail)


@pytest.fixture
def approval():
    approval_id = f"pytest-{uuid.uuid4()}"
    save_approval(approval_id, {"session_id": "", "user_email": OWNER, "question": "Q", "sql": "SELECT 1"})
    return approval_id


# --- PII -------------------------------------------------------------------

def test_analyst_cannot_unmask_pii_with_aliases_or_string_functions(_customer):
    sql = (
        "SELECT full_name AS a, REVERSE(phone) AS b, SPLIT_PART(email, '@', 1) AS c, "
        "ARRAY_AGG(phone) AS d, STRING_AGG(full_name, '-') AS e "
        f"FROM customers WHERE customer_id = {_customer} GROUP BY full_name, phone, email"
    )
    ok, safe_sql, reason = validate_and_sanitize_sql(sql)
    assert ok, reason
    _, rows = execute_readonly_query(safe_sql, role="analyst")
    assert rows == [
        {"a": "N*** T***", "b": "123****890", "c": "***", "d": ["098****321"], "e": "N*** T***"}
    ]


def test_analyst_cannot_filter_on_real_pii():
    _, rows = execute_readonly_query(f"SELECT customer_id FROM customers WHERE phone = '{PHONE}'", role="analyst")
    assert rows == []


@pytest.mark.parametrize("table", ["public.customers", "users", "query_logs", "app_sessions", "rag_documents"])
def test_analyst_role_is_denied_raw_and_internal_tables(table):
    with pytest.raises(DBAPIError, match="permission denied"):
        execute_readonly_query(f"SELECT 1 FROM {table} LIMIT 1", role="analyst")


def test_admin_still_reads_full_pii(_customer):
    _, rows = execute_readonly_query(
        f"SELECT full_name, phone, email FROM customers WHERE customer_id = {_customer}", role="admin"
    )
    assert rows == [{"full_name": NAME, "phone": PHONE, "email": EMAIL}]


def test_reads_customer_pii_ignores_output_alias():
    assert reads_customer_pii("SELECT full_name AS x FROM customers")
    assert reads_customer_pii("SELECT * FROM customers")
    assert not reads_customer_pii("SELECT city, COUNT(*) FROM customers GROUP BY city")
    assert not reads_customer_pii("SELECT product_name FROM products")


# --- HITL approvals and sessions -------------------------------------------

def test_approve_rejects_unknown_id():
    with pytest.raises(ApprovalNotFoundError):
        run_phase_b("khong-ton-tai", "SELECT 1 AS a", user_email=OWNER)


def test_approve_rejects_other_users_and_keeps_approval(approval):
    for approved in (True, False):
        with pytest.raises(ApprovalNotFoundError):
            run_phase_b(approval, "SELECT 1 AS a", role="admin", approved=approved, user_email=OTHER)
    assert get_approval(approval) is not None


def test_approval_runs_once_and_flags_masked_pii(approval, _customer):
    sql = f"SELECT full_name AS x FROM customers WHERE customer_id = {_customer}"
    result = run_phase_b(approval, sql, user_email=OWNER)
    assert result["rows"] == [{"x": "N*** T***"}]
    assert result["pii_masked"] is True
    with pytest.raises(ApprovalNotFoundError):
        run_phase_b(approval, sql, user_email=OWNER)


def test_rejected_edit_can_be_corrected_and_approved_again(approval):
    with pytest.raises(ValueError):
        run_phase_b(approval, "DELETE FROM orders", user_email=OWNER)
    assert run_phase_b(approval, "SELECT 1 AS a", user_email=OWNER)["rows"] == [{"a": 1}]


def test_edited_sql_is_cost_checked_again(approval, monkeypatch):
    plan = {"ok": True, "estimated_rows": 1, "estimated_bytes": 10**9, "total_cost": 1.0, "error": ""}
    monkeypatch.setattr(workflow, "run_explain", lambda *_a, **_k: plan)
    with pytest.raises(ValueError, match="chi phí"):
        run_phase_b(approval, "SELECT 1 AS a", user_email=OWNER)


def test_failed_execution_restores_approval(approval, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("timeout")

    monkeypatch.setattr(workflow, "execute_readonly_query", boom)
    with pytest.raises(RuntimeError):
        run_phase_b(approval, "SELECT 1 AS a", user_email=OWNER)
    assert get_approval(approval) is not None


def test_sessions_are_isolated_per_user():
    sid = f"pytest-{uuid.uuid4()}"
    scoped = workflow._scoped_session_id(sid, OWNER)
    append_session_turn(scoped, "turn", {"question": "Bí mật", "sql": ""})
    try:
        assert "Bí mật" not in workflow._get_history_text(workflow._scoped_session_id(sid, OTHER))
        clear_session(sid, OTHER)
        assert len(get_session(scoped)) == 1
    finally:
        clear_session(sid, OWNER)
    assert get_session(scoped) == []


# --- SQL guard -------------------------------------------------------------

@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        ("LIMIT ALL", 500),
        ("LIMIT NULL", 500),
        ("LIMIT 100 * 100", 500),
        ("LIMIT 9999", 500),
        ("LIMIT 7", 7),
        ("FETCH FIRST 9999 ROWS ONLY", 500),
        ("FETCH FIRST 3 ROWS ONLY", 3),
        ("FETCH FIRST 3 ROWS WITH TIES", 500),
    ],
)
def test_guard_always_enforces_row_limit(tail, expected):
    ok, sql, reason = validate_and_sanitize_sql(f"SELECT order_id FROM orders ORDER BY order_id {tail}")
    assert ok, reason
    assert sql.endswith(f"LIMIT {expected}")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM query_logs",
        "SELECT * FROM users",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM analyst_safe.customers",
        "WITH query_logs AS (SELECT 1) SELECT * FROM public.query_logs",
        "SELECT PG_SLEEP(9)",
        "SELECT pg_catalog.set_config('role', 'bizpulse_readonly', true)",
        "SELECT QUERY_TO_XML('SELECT * FROM public.customers', true, true, '')",
        "SELECT * FROM TS_STAT('SELECT 1')",
        "SELECT * INTO stolen FROM customers",
        "SELECT * FROM orders FOR UPDATE",
    ],
)
def test_guard_blocks_internal_tables_and_unsafe_functions(sql):
    ok, sanitized, reason = validate_and_sanitize_sql(sql)
    assert (ok, sanitized) == (False, "")
    assert reason


# --- JWT secret and login rate limit ---------------------------------------

@pytest.mark.parametrize("raw", [None, *sorted(INSECURE_JWT_SECRETS)])
def test_published_jwt_secrets_are_never_used(raw):
    first, second = resolve_jwt_secret(raw), resolve_jwt_secret(raw)
    assert first not in INSECURE_JWT_SECRETS
    assert first != second
    assert resolve_jwt_secret("a-real-secret") == "a-real-secret"


class _Request:
    def __init__(self, forwarded: str) -> None:
        self.headers = {"x-forwarded-for": forwarded}
        self.client = type("Client", (), {"host": "10.0.0.1"})()


def test_forwarded_header_is_only_trusted_behind_proxy(monkeypatch):
    request = _Request("6.6.6.6, 203.0.113.9")
    monkeypatch.setattr(rate_limit, "TRUSTED_PROXY_HOPS", 0)
    assert rate_limit._client_ip(request) == "10.0.0.1"
    monkeypatch.setattr(rate_limit, "TRUSTED_PROXY_HOPS", 1)
    assert rate_limit._client_ip(request) == "203.0.113.9"


def test_login_attempts_are_limited_per_account():
    rate_limit.login_limiter.reset()
    try:
        for _ in range(10):
            rate_limit.enforce_account_login_rate_limit("Admin@bizpulse.vn")
        with pytest.raises(HTTPException) as exc_info:
            rate_limit.enforce_account_login_rate_limit("admin@bizpulse.vn ")
        assert exc_info.value.status_code == 429
    finally:
        rate_limit.login_limiter.reset()
