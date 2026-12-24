"""Pipeline trace helpers for the 8-step BizPulse-AI execution tracker."""

from typing import Any

BASE_STEPS: list[tuple[str, str]] = [
    ("classify_intent", "1. Phân loại ý định (LangGraph)"),
    ("hybrid_rag", "2. Truy xuất ngữ cảnh (Hybrid RAG)"),
    ("generate_sql", "3. Sinh câu lệnh SQL (LLM)"),
    ("sql_guard", "4. Kiểm duyệt bảo mật (sqlglot AST)"),
    ("pg_explain", "5. Ước lượng truy vấn (EXPLAIN)"),
    ("hitl_gate", "6. Cổng duyệt con người (HITL)"),
    ("db_execute", "7. Thực thi chỉ đọc (PostgreSQL)"),
    ("pii_and_ai", "8. Che PII & Phân tích AI"),
]

# Backward-compatible alias
PIPELINE_STEP_DEFS = BASE_STEPS


def format_bytes_vi(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB".replace(".", ",")
    return f"{num_bytes / (1024 * 1024):.1f} MB".replace(".", ",")


def clip_text(text: str, limit: int = 200) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "..."


def init_trace() -> list[dict[str, Any]]:
    return [
        {
            "step_id": sid,
            "title": title,
            "status": "skipped",
            "duration_ms": 0,
            "detail": "",
        }
        for sid, title in BASE_STEPS
    ]


def set_step(
    trace: list[dict[str, Any]],
    step_id: str,
    status: str,
    duration_ms: int = 0,
    detail: str = "",
) -> None:
    for item in trace:
        if item["step_id"] == step_id:
            item["status"] = status
            item["duration_ms"] = int(max(0, duration_ms))
            item["detail"] = detail
            return


def calc_total_ms(trace: list[dict[str, Any]]) -> int:
    return sum(int(s.get("duration_ms", 0)) for s in trace)
