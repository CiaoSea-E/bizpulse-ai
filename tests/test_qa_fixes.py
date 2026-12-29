"""Unit tests covering QA bugfixes: dynamic trace KPI/provider, SSE repair_sql, safe EXPLAIN errors, analyze_results, and glossary auth."""

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.agents import nodes, workflow  # noqa: E402
from backend.app.main import app  # noqa: E402


def test_format_provider_short():
    assert workflow._format_provider_short("gemini:gemini-3.5-flash-lite") == "Gemini"
    assert workflow._format_provider_short("groq:openai/gpt-oss-120b") == "Groq"
    assert workflow._format_provider_short("") == "LLM"


def test_format_rag_detail_uses_dynamic_counts():
    state = {"schema_count": 5, "glossary_count": 6, "fewshot_count": 4}
    assert workflow._format_rag_detail(state) == "5 bảng + 6 KPI + 4 mẫu Few-shot (pgvector + RRF)"
    fallback_state = {"schemas": ["s1"] * 5, "glossary": ["g1"] * 7, "few_shots": ["f1"] * 3}
    assert workflow._format_rag_detail(fallback_state) == "5 bảng + 7 KPI + 3 mẫu Few-shot (pgvector + RRF)"


def test_emit_step_events_repair_sql_closes_as_done():
    evts = workflow._emit_step_events(
        "repair_sql",
        {"retry_count": 2, "provider_used": "gemini:gemini-3.5-flash-lite", "t_sql_ms": 1450},
    )
    assert len(evts) == 1
    assert evts[0]["step_id"] == "generate_sql"
    assert evts[0]["status"] == "done"
    assert evts[0]["duration_ms"] == 1450
    assert "(tự sửa lần 2)" in evts[0]["detail"]
    assert "gemini:gemini-3.5-flash-lite" in evts[0]["detail"]


def test_emit_step_events_classify_intent_uses_actual_provider():
    evts = workflow._emit_step_events(
        "classify_intent",
        {"intent": "valid_sql", "status": None, "t_intent_ms": 300, "intent_provider": "gemini:gemini-3.5-flash-lite"},
    )
    assert evts[0]["detail"] == "Nhận diện: valid_sql (Gemini)"


def test_sanitize_explain_error_vi_hides_raw_driver_details():
    raw = '(psycopg2.errors.UndefinedColumn) column "no_such_column" does not exist\nLINE 1: EXPLAIN SELECT no_such_column FROM orders'
    safe = nodes.sanitize_explain_error_vi(raw)
    assert "psycopg2" not in safe
    assert "EXPLAIN SELECT" not in safe
    assert "no_such_column" not in safe
    assert "cột không tồn tại" in safe


def test_build_full_summary_reports_all_null_numeric_column():
    summary = nodes._build_full_summary(["total_revenue"], [{"total_revenue": None}])
    assert "total_revenue" in summary
    assert "NULL" in summary


def test_analyze_results_passes_sql_and_safe_analyst_fallback(monkeypatch):
    captured: dict[str, str] = {}

    def fake_llm(messages, **_kwargs):
        captured["user"] = messages[-1]["content"]
        return json.dumps({"insights": [], "follow_ups": [], "chart": {"type": "none"}}), "groq:test"

    monkeypatch.setattr(nodes, "call_llm", fake_llm)
    sql = "SELECT c.customer_id FROM customers c GROUP BY c.customer_id HAVING SUM(0) > 100"
    insights, _follow_ups, _chart, _prov = nodes.analyze_results(
        "Khách hàng có tổng chi tiêu cao",
        ["customer_id"],
        [{"customer_id": 1}, {"customer_id": 2}],
        pii_masked=False,
        sql=sql,
        role="analyst",
    )
    assert sql in captured["user"]
    joined = " ".join(insights)
    assert "Admin" not in joined
    assert "không chứa thông tin cá nhân" in joined
    assert "customer_id" not in joined


def test_get_glossary_requires_authentication():
    client = TestClient(app)
    resp = client.get("/api/glossary")
    assert resp.status_code == 401
