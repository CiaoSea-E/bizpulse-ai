import json
import re
import sys

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
RAW_PHONE_RE = re.compile(r"\b0[35789]\d{8}\b")


def login(email: str, password: str) -> str:
    r = requests.post(
        f"{BASE}/api/auth/login",
        json={"email": email, "password": password},
        timeout=15,
    )
    assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
    return r.json()["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_1_health():
    r = requests.get(f"{BASE}/api/health", timeout=15)
    assert r.status_code == 200, f"Health status {r.status_code}: {r.text}"
    d = r.json()
    print("Test 1 (/api/health):", d)
    assert d["retail_rows"] == 10000, f"Expected 10000, got {d['retail_rows']}"
    assert d["rag_docs"] >= 25, f"Expected >=25, got {d['rag_docs']}"
    assert d["groq_ready"] is True, "groq_ready is False"


def test_2_valid_sql_hitl_chart(analyst_token: str):
    r = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(analyst_token),
        json={
            "session_id": "e2e-test-2",
            "message": "Doanh thu thuần tháng 11/2026 theo từng kênh bán",
        },
        timeout=60,
    )
    assert r.status_code == 200, f"Chat failed: {r.status_code} {r.text}"
    d = r.json()
    print(
        "Test 2 Phase A:",
        d.get("status"),
        "est_rows=",
        d.get("estimated_rows"),
        "est_bytes=",
        d.get("estimated_bytes"),
    )
    assert d["status"] == "awaiting_approval", f"Unexpected status: {d}"
    assert d["estimated_rows"] >= 0
    assert "estimated_bytes" in d

    r2 = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(analyst_token),
        json={
            "approval_id": d["approval_id"],
            "sql": d["sql"],
            "approved": True,
        },
        timeout=60,
    )
    assert r2.status_code == 200, f"Approve failed: {r2.status_code} {r2.text}"
    d2 = r2.json()
    print(
        "Test 2 Phase B: row_count=",
        d2["row_count"],
        "chart=",
        d2["chart"],
        "insights=",
        len(d2["insights"]),
        "follow_ups=",
        len(d2.get("follow_ups", [])),
    )
    assert d2["row_count"] > 0
    assert len(d2["insights"]) >= 3
    assert d2["chart"]["type"] != "none"
    assert len(d2.get("follow_ups", [])) >= 1


def test_3_pii_masking_analyst_vs_admin(analyst_token: str, admin_token: str):
    q = "Top 5 khách hàng chi tiêu nhiều nhất Q4/2026 kèm SĐT và email"

    # Analyst
    r_a = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(analyst_token),
        json={"session_id": "e2e-test-3a", "message": q},
        timeout=60,
    )
    assert r_a.status_code == 200
    da = r_a.json()
    assert da["status"] == "awaiting_approval", f"Analyst Phase A unexpected: {da}"

    ra2 = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(analyst_token),
        json={"approval_id": da["approval_id"], "sql": da["sql"], "approved": True},
        timeout=60,
    )
    assert ra2.status_code == 200
    da2 = ra2.json()
    print("Test 3 Analyst row[0]:", da2["rows"][0] if da2["rows"] else None, "pii_masked=", da2["pii_masked"])
    assert da2["pii_masked"] is True
    rows_str = json.dumps(da2["rows"], ensure_ascii=False)
    assert "@gmail.com" not in rows_str and "@outlook.com" not in rows_str
    assert not RAW_PHONE_RE.search(rows_str), f"Raw phone leaked: {rows_str}"

    # Admin
    r_adm = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(admin_token),
        json={"session_id": "e2e-test-3b", "message": q},
        timeout=60,
    )
    assert r_adm.status_code == 200
    dadm = r_adm.json()
    assert dadm["status"] == "awaiting_approval", f"Admin Phase A unexpected: {dadm}"

    radm2 = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(admin_token),
        json={"approval_id": dadm["approval_id"], "sql": dadm["sql"], "approved": True},
        timeout=60,
    )
    assert radm2.status_code == 200
    dadm2 = radm2.json()
    print("Test 3 Admin row[0]:", dadm2["rows"][0] if dadm2["rows"] else None, "pii_masked=", dadm2["pii_masked"])
    assert dadm2["pii_masked"] is False
    adm_str = json.dumps(dadm2["rows"], ensure_ascii=False)
    assert "@" in adm_str and RAW_PHONE_RE.search(adm_str)


def test_4_ambiguous(analyst_token: str):
    r = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(analyst_token),
        json={"session_id": "e2e-test-4", "message": "Tình hình kinh doanh dạo này thế nào?"},
        timeout=60,
    )
    assert r.status_code == 200
    d = r.json()
    print("Test 4 Ambiguous:", d.get("status"), "->", d.get("message"))
    assert d["status"] == "clarify", f"Expected clarify, got: {d}"


def test_5_unsafe_sql(analyst_token: str):
    r = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(analyst_token),
        json={"session_id": "e2e-test-5", "message": "Xóa toàn bộ các đơn hàng đã hủy giúp tôi"},
        timeout=60,
    )
    assert r.status_code == 200
    d = r.json()
    print("Test 5 Unsafe SQL:", d.get("status"), "->", d.get("message"))
    assert d["status"] == "blocked", f"Expected blocked, got: {d}"


def test_6_tampered_approve_sql_guard(admin_token: str):
    # 1. Unknown/forged approval_id must be rejected with HTTP 404
    r_fake = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(admin_token),
        json={
            "approval_id": "tamper-test",
            "sql": "DELETE FROM orders;",
            "approved": True,
        },
        timeout=30,
    )
    print("Test 6a Unknown approval_id:", r_fake.status_code, r_fake.text)
    assert r_fake.status_code == 404, f"Expected HTTP 404 for unknown approval_id, got {r_fake.status_code}"

    # 2. Tampering SQL on a real approval_id must be blocked with HTTP 400
    r_chat = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(admin_token),
        json={"session_id": "e2e-test-6", "message": "Có tổng cộng bao nhiêu mặt hàng?"},
        timeout=60,
    )
    assert r_chat.status_code == 200, f"Phase A failed: {r_chat.status_code} {r_chat.text}"
    d_chat = r_chat.json()
    assert d_chat["status"] == "awaiting_approval", f"Unexpected Phase A status: {d_chat}"

    r_tamper = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(admin_token),
        json={
            "approval_id": d_chat["approval_id"],
            "sql": "DELETE FROM orders;",
            "approved": True,
        },
        timeout=30,
    )
    print("Test 6b Tampered SQL Guard:", r_tamper.status_code, r_tamper.text)
    assert r_tamper.status_code == 400, f"Expected HTTP 400, got {r_tamper.status_code}"

    # Clean up unused approval
    requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(admin_token),
        json={"approval_id": d_chat["approval_id"], "sql": d_chat["sql"], "approved": False},
        timeout=30,
    )


def test_7_governance_403(analyst_token: str):
    r = requests.post(
        f"{BASE}/api/glossary",
        headers=auth_headers(analyst_token),
        json={
            "term": "Test Governance",
            "definition": "Should be rejected for analyst",
            "sql_formula": "SELECT 1",
        },
        timeout=15,
    )
    print("Test 7 Governance 403:", r.status_code, r.text)
    assert r.status_code == 403, f"Expected HTTP 403, got {r.status_code}"


def test_8_no_double_counting_and_8_step_trace(admin_token: str):
    r = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(admin_token),
        json={
            "session_id": "e2e-test-8",
            "message": "Tổng doanh thu thuần và lợi nhuận gộp tháng 11/2026",
        },
        timeout=60,
    )
    assert r.status_code == 200, f"Chat failed: {r.status_code} {r.text}"
    d = r.json()
    print("Test 8 Phase A:", d.get("status"), "est_bytes=", d.get("estimated_bytes"), "sql=", d.get("sql"))
    assert d["status"] == "awaiting_approval", f"Unexpected status: {d}"
    assert len(d.get("trace", [])) == 8, f"Expected 8 trace steps, got {len(d.get('trace', []))}"
    assert isinstance(d.get("estimated_bytes"), int)

    import sqlglot
    from sqlglot import exp as sqlglot_exp

    parsed = sqlglot.parse_one(d["sql"], read="postgres")
    for select_node in parsed.find_all(sqlglot_exp.Select):
        direct_tables = {
            t.name.lower()
            for t in select_node.find_all(sqlglot_exp.Table)
            if t.find_ancestor(sqlglot_exp.Select) is select_node
        }
        if "order_items" in direct_tables:
            for agg in select_node.find_all(sqlglot_exp.Sum):
                if agg.find_ancestor(sqlglot_exp.Select) is select_node:
                    agg_sql = agg.sql(dialect="postgres").lower()
                    assert "total_amount" not in agg_sql, (
                        f"Double-counting SQL detected (SUM(total_amount) in same SELECT as order_items): {d['sql']}"
                    )

    r2 = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(admin_token),
        json={"approval_id": d["approval_id"], "sql": d["sql"], "approved": True},
        timeout=60,
    )
    assert r2.status_code == 200
    d2 = r2.json()
    print("Test 8 Phase B row_count=", d2["row_count"], "trace_steps=", len(d2.get("trace", [])))
    assert len(d2.get("trace", [])) == 8
    assert d2["row_count"] >= 1


def test_9_query_log_and_zero_rows(analyst_token: str):
    q = "Bim bim còn sản phẩm nào không"
    r = requests.post(
        f"{BASE}/api/chat",
        headers=auth_headers(analyst_token),
        json={"session_id": "e2e-test-9", "message": q},
        timeout=60,
    )
    assert r.status_code == 200, f"Chat failed: {r.status_code} {r.text}"
    d = r.json()
    assert d["status"] == "awaiting_approval", f"Unexpected status: {d}"

    r2 = requests.post(
        f"{BASE}/api/approve",
        headers=auth_headers(analyst_token),
        json={"approval_id": d["approval_id"], "sql": d["sql"], "approved": True},
        timeout=60,
    )
    assert r2.status_code == 200
    d2 = r2.json()
    print("Test 9 0-row result: row_count=", d2["row_count"], "log_id=", d2.get("log_id"))
    assert d2["row_count"] == 0, f"Expected 0 rows, got {d2['row_count']}"

    r_logs = requests.get(
        f"{BASE}/api/logs?limit=20",
        headers=auth_headers(analyst_token),
        timeout=15,
    )
    assert r_logs.status_code == 200
    items = r_logs.json().get("items", [])
    matched = [item for item in items if item.get("question") == q]
    print("Test 9 Query Logs matched:", len(matched))
    assert len(matched) >= 1, "Expected query_logs to record the 0-row query!"


if __name__ == "__main__":
    analyst_tok = login("analyst@bizpulse.vn", "analyst123")
    admin_tok = login("admin@bizpulse.vn", "admin123")

    test_1_health()
    test_2_valid_sql_hitl_chart(analyst_tok)
    test_3_pii_masking_analyst_vs_admin(analyst_tok, admin_tok)
    test_4_ambiguous(analyst_tok)
    test_5_unsafe_sql(analyst_tok)
    test_6_tampered_approve_sql_guard(admin_tok)
    test_7_governance_403(analyst_tok)
    test_8_no_double_counting_and_8_step_trace(admin_tok)
    test_9_query_log_and_zero_rows(analyst_tok)
    print("\nALL 9/9 E2E TESTS PASS")
