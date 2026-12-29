"""LangGraph nodes and result analysis helpers for BizPulse-AI."""

import json
import logging
import re
import time
import uuid
from collections import Counter
from typing import Any

from backend.app.agents.prompts import (
    ANALYZE_RESULTS_SYSTEM_PROMPT,
    CLASSIFY_INTENT_SYSTEM_PROMPT,
    GENERATE_SQL_SYSTEM_PROMPT,
    REPAIR_SQL_SYSTEM_PROMPT,
)
from backend.app.agents.state import AgentState
from backend.app.agents.trace import format_bytes_vi
from backend.app.core.config import (
    COST_MAX_BYTES,
    COST_MAX_COST,
    COST_WARN_BYTES,
    COST_WARN_COST,
)
from backend.app.core.db import run_explain
from backend.app.core.llm import call_llm, extract_json
from backend.app.core.state_store import append_session_turn
from backend.app.rag.retriever import hybrid_retrieve
from backend.app.security.sql_guard import validate_and_sanitize_sql

logger = logging.getLogger(__name__)


def save_turn(
    session_id: str,
    question: str,
    sql: str = "",
    reply: str = "",
    summary: str = "",
) -> None:
    if not session_id:
        return
    append_session_turn(
        session_id,
        "turn",
        {"question": question, "sql": sql, "reply": reply, "summary": summary},
    )


def classify_intent_node(state: AgentState) -> AgentState:
    t0 = time.perf_counter()
    question = state["question"]
    history_text = state.get("history_text", "")
    user_prompt = f"Lịch sử hội thoại gần đây:\n{history_text}\n\nCâu hỏi hiện tại: {question}"

    raw, provider = call_llm(
        [
            {"role": "system", "content": CLASSIFY_INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        json_mode=True,
    )
    t_ms = int((time.perf_counter() - t0) * 1000)
    parsed = extract_json(raw)
    intent = parsed.get("intent", "valid_sql")
    msg = parsed.get("message_vi", "")

    if intent == "unsafe_sql":
        reply = msg or "Yêu cầu bị từ chối: Hệ thống chỉ hỗ trợ truy vấn đọc (SELECT) và bảo vệ an toàn dữ liệu."
        save_turn(state["session_id"], question, reply=reply)
        return {"intent": "unsafe_sql", "status": "blocked", "response_message": reply, "provider_used": provider, "intent_provider": provider, "t_intent_ms": t_ms}

    if intent == "out_of_scope":
        reply = msg or "Xin lỗi, câu hỏi nằm ngoài phạm vi dữ liệu bán lẻ & tồn kho của hệ thống."
        save_turn(state["session_id"], question, reply=reply)
        return {"intent": "out_of_scope", "status": "out_of_scope", "response_message": reply, "provider_used": provider, "intent_provider": provider, "t_intent_ms": t_ms}

    if intent == "ambiguous":
        reply = msg or "Bạn muốn xem cụ thể chỉ số nào (doanh thu, lợi nhuận, hay tồn kho) và trong khoảng thời gian nào (ví dụ tháng 10 hoặc tháng 11/2026)?"
        save_turn(state["session_id"], question, reply=reply)
        return {"intent": "ambiguous", "status": "clarify", "response_message": reply, "provider_used": provider, "intent_provider": provider, "t_intent_ms": t_ms}

    return {"intent": "valid_sql", "retry_count": 0, "provider_used": provider, "intent_provider": provider, "t_intent_ms": t_ms}


def retrieve_context_node(state: AgentState) -> AgentState:
    t0 = time.perf_counter()
    rag = hybrid_retrieve(state["question"], top_k_fewshot=4)
    t_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "schemas": rag["schemas"],
        "glossary": rag["glossary"],
        "few_shots": rag["few_shots"],
        "retrieved_sources": rag["sources"],
        "schema_count": len(rag["schemas"]),
        "glossary_count": len(rag["glossary"]),
        "fewshot_count": len(rag["few_shots"]),
        "t_rag_ms": t_ms,
    }


def generate_sql_node(state: AgentState) -> AgentState:
    t0 = time.perf_counter()
    schemas_txt = "\n\n".join(state.get("schemas", []))
    glossary_txt = "\n\n".join(state.get("glossary", []))
    fewshots_txt = "\n\n".join(state.get("few_shots", []))
    history_text = state.get("history_text", "")

    user_prompt = (
        f"=== SCHEMA 5 BẢNG ===\n{schemas_txt}\n\n"
        f"=== TỪ ĐIỂN KPI SME ===\n{glossary_txt}\n\n"
        f"=== CÂU HỎI & SQL MẪU ===\n{fewshots_txt}\n\n"
        f"=== LỊCH SỬ HỘI THOẠI ===\n{history_text}\n\n"
        f"=== CÂU HỎI CẦN TRẢ LỜI ===\n{state['question']}"
    )

    raw, provider = call_llm(
        [
            {"role": "system", "content": GENERATE_SQL_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        json_mode=True,
    )
    t_ms = int((time.perf_counter() - t0) * 1000)
    parsed = extract_json(raw)
    return {
        "sql": parsed.get("sql", "").strip(),
        "explanation_vi": parsed.get("explanation_vi", "Truy vấn dữ liệu theo yêu cầu."),
        "provider_used": provider,
        "t_sql_ms": t_ms,
    }


def cost_block_message(est_bytes: int, total_cost: float) -> str:
    """Return the block reason when a query exceeds the cost ceiling, else an empty string."""
    if est_bytes <= COST_MAX_BYTES and total_cost <= COST_MAX_COST:
        return ""
    return (
        f"Vượt ngưỡng chi phí quét tối đa (~{format_bytes_vi(est_bytes)} • Cost {total_cost:.1f}). "
        "Vui lòng thêm điều kiện lọc ngày hoặc nhóm dữ liệu."
    )


def sanitize_explain_error_vi(raw_err: str) -> str:
    """Convert raw psycopg2/SQLAlchemy EXPLAIN errors into safe Vietnamese messages."""
    err_l = (raw_err or "").lower()
    if "undefinedcolumn" in err_l or ("column" in err_l and "does not exist" in err_l):
        return "Câu lệnh SQL tham chiếu cột không tồn tại. Vui lòng kiểm tra lại tên cột và bấm duyệt lại."
    if "undefinedtable" in err_l or ("relation" in err_l and "does not exist" in err_l):
        return "Câu lệnh SQL tham chiếu bảng không tồn tại hoặc không có quyền truy cập."
    if "syntaxerror" in err_l or "syntax error" in err_l:
        return "Câu lệnh SQL sai cú pháp PostgreSQL. Vui lòng chỉnh sửa lại rồi bấm duyệt."
    if "permission denied" in err_l:
        return "Bạn không có quyền truy cập bảng hoặc đối tượng được tham chiếu trong câu lệnh SQL."
    if "undefinedfunction" in err_l or ("function" in err_l and "does not exist" in err_l):
        return "Câu lệnh SQL sử dụng hàm không hợp lệ hoặc không khớp kiểu dữ liệu."
    if "groupingerror" in err_l or "must appear in the group by" in err_l:
        return "Lỗi gom nhóm SQL (GROUP BY thiếu cột). Vui lòng chỉnh sửa lại câu lệnh."
    if "divisionbyzero" in err_l or "division by zero" in err_l:
        return "Phép chia cho 0 trong câu lệnh SQL (hãy dùng NULLIF ở mẫu số)."
    if "timeout" in err_l:
        return "Truy vấn ước lượng vượt quá thời gian cho phép. Vui lòng thu hẹp phạm vi dữ liệu."
    return "Câu lệnh SQL không hợp lệ khi kiểm tra EXPLAIN trên PostgreSQL. Vui lòng chỉnh sửa lại rồi bấm duyệt."


def validate_and_explain_node(state: AgentState) -> AgentState:
    raw_sql = state.get("sql", "")
    t0_guard = time.perf_counter()
    is_safe, sanitized_sql, reason = validate_and_sanitize_sql(raw_sql)
    t_guard_ms = int((time.perf_counter() - t0_guard) * 1000)
    if not is_safe:
        return {"error_msg": f"sql_guard từ chối: {reason}", "sql": raw_sql, "t_guard_ms": t_guard_ms, "guard_blocked_reason": reason, "cost_blocked": False}

    t0_exp = time.perf_counter()
    exp = run_explain(sanitized_sql, role=state.get("role", "analyst"))
    t_exp_ms = int((time.perf_counter() - t0_exp) * 1000)
    if not exp["ok"]:
        return {"error_msg": f"PostgreSQL EXPLAIN lỗi: {exp['error']}", "sql": sanitized_sql, "t_guard_ms": t_guard_ms, "t_explain_ms": t_exp_ms, "guard_blocked_reason": "", "cost_blocked": False}

    est_rows = exp["estimated_rows"]
    est_bytes = exp["estimated_bytes"]
    total_cost = exp["total_cost"]

    warn_msg = cost_block_message(est_bytes, total_cost)
    if warn_msg:
        return {
            "sql": sanitized_sql, "estimated_rows": est_rows, "estimated_bytes": est_bytes,
            "total_cost": total_cost, "cost_status": "blocked", "cost_warning_vi": warn_msg,
            "cost_blocked": True, "error_msg": "", "status": "blocked",
            "t_guard_ms": t_guard_ms, "t_explain_ms": t_exp_ms, "guard_blocked_reason": "",
        }

    if est_bytes > COST_WARN_BYTES or total_cost > COST_WARN_COST:
        cost_status = "warning"
        cost_warning_vi = (
            f"Cảnh báo chi phí quét lớn: dự kiến ~{est_rows} dòng • "
            f"~{format_bytes_vi(est_bytes)} (Cost {total_cost:.1f})."
        )
    else:
        cost_status = "normal"
        cost_warning_vi = ""

    return {
        "sql": sanitized_sql,
        "estimated_rows": est_rows,
        "estimated_bytes": est_bytes,
        "total_cost": total_cost,
        "cost_status": cost_status,
        "cost_warning_vi": cost_warning_vi,
        "cost_blocked": False,
        "error_msg": "",
        "status": "awaiting_approval",
        "approval_id": str(uuid.uuid4()),
        "t_guard_ms": t_guard_ms,
        "t_explain_ms": t_exp_ms,
        "guard_blocked_reason": "",
    }


def repair_sql_node(state: AgentState) -> AgentState:
    t0 = time.perf_counter()
    retries = state.get("retry_count", 0) + 1
    schemas_txt = "\n\n".join(state.get("schemas", []))
    user_prompt = (
        f"Câu hỏi gốc: {state['question']}\n"
        f"SQL bị lỗi:\n{state.get('sql', '')}\n\n"
        f"Thông báo lỗi:\n{state.get('error_msg', '')}\n\n"
        f"Schema tham khảo:\n{schemas_txt}"
    )

    raw, provider = call_llm(
        [
            {"role": "system", "content": REPAIR_SQL_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        json_mode=True,
        prefer_gemini=True,
    )
    t_ms = int((time.perf_counter() - t0) * 1000)
    parsed = extract_json(raw)
    return {
        "sql": parsed.get("sql", "").strip(),
        "explanation_vi": parsed.get("explanation_vi", state.get("explanation_vi", "")),
        "retry_count": retries,
        "provider_used": provider,
        "t_sql_ms": state.get("t_sql_ms", 0) + t_ms,
    }


ID_COL_RE = re.compile(r"(^id$|_id$|^ma_|_code$|^sku$)", re.IGNORECASE)
PREFERRED_LABEL_COLS = (
    "product_name",
    "full_name",
    "customer_name",
    "channel",
    "category",
    "order_date",
    "month",
)
CODE_LABEL_COLS = ("sku", "order_code")


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _pick_label_col(columns: list[str], text_cols: list[str]) -> str:
    lower_map = {c.lower(): c for c in columns}
    for pref in PREFERRED_LABEL_COLS:
        if pref in lower_map and lower_map[pref] in text_cols:
            return lower_map[pref]
    non_code = [c for c in text_cols if c.lower() not in CODE_LABEL_COLS and not ID_COL_RE.search(c)]
    if non_code:
        return non_code[0]
    if text_cols:
        return text_cols[0]
    return columns[0]


NON_SUMMABLE_COL_RE = re.compile(
    r"(^|_)(pct|percent|ratio|rate|margin|avg|mean|unit_price|cost_price|ty_le|ty_suat|bien)(_|$)",
    re.IGNORECASE,
)


def _is_repeated_entity_metric(
    col: str,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> bool:
    """Detect metrics like total_stock repeated unchanged across multiple channels for the same product."""
    if len(rows) < 3:
        return False
    col_lower = col.lower()
    if "stock" not in col_lower:
        return False
    entity_col = next((c for c in columns if c.lower() in ("product_id", "product_name", "sku")), None)
    channel_col = next((c for c in columns if c.lower() in ("channel", "warehouse_location")), None)
    if not entity_col or not channel_col:
        return False
    seen_pairs = 0
    same_value_pairs = 0
    entity_vals: dict[str, set[Any]] = {}
    for r in rows:
        ent = r.get(entity_col)
        if ent is None:
            continue
        key = str(ent)
        entity_vals.setdefault(key, set()).add(r.get(col))
    counts = Counter(str(r.get(entity_col)) for r in rows if r.get(entity_col) is not None)
    for key, cnt in counts.items():
        if cnt > 1:
            seen_pairs += 1
            if len(entity_vals.get(key, set())) == 1:
                same_value_pairs += 1
    return seen_pairs > 0 and same_value_pairs == seen_pairs


def _build_full_summary(columns: list[str], rows: list[dict[str, Any]]) -> str:
    lines = [f"- Tổng số dòng kết quả: {len(rows)}"]
    if len(rows) >= 500:
        lines.append(
            "- CẢNH BÁO: Kết quả đã chạm ngưỡng giới hạn hiển thị 500 dòng "
            "(dữ liệu có thể chưa đầy đủ toàn hệ thống) — KHÔNG được khẳng định tổng này là tổng toàn hệ thống."
        )

    text_cols = [
        c for c in columns if not ID_COL_RE.search(c) and any(isinstance(r.get(c), str) for r in rows)
    ]
    label_col = _pick_label_col(columns, text_cols) if text_cols else None

    for col in columns:
        if ID_COL_RE.search(col):
            continue
        vals = [r.get(col) for r in rows if r.get(col) is not None]
        if not vals:
            lines.append(f"- Cột `{col}`: toàn bộ giá trị là NULL (không có bản ghi khớp điều kiện tính tổng/thống kê)")
            continue
        num_pairs = [(float(r[col]), r) for r in rows if _is_number(r.get(col))]
        if num_pairs and len(num_pairs) == len(vals):
            num_vals = [p[0] for p in num_pairs]
            min_pair = min(num_pairs, key=lambda x: x[0])
            max_pair = max(num_pairs, key=lambda x: x[0])
            avg = sum(num_vals) / len(num_vals)
            non_summable = bool(NON_SUMMABLE_COL_RE.search(col)) or _is_repeated_entity_metric(
                col, columns, rows
            )

            parts: list[str] = []
            if label_col and label_col in columns:
                min_lbl = str(min_pair[1].get(label_col, "")).strip()
                max_lbl = str(max_pair[1].get(label_col, "")).strip()
                parts.append(f"min={min_pair[0]:.2f} ({min_lbl})")
                parts.append(f"max={max_pair[0]:.2f} ({max_lbl})")
            else:
                parts.append(f"min={min_pair[0]:.2f}")
                parts.append(f"max={max_pair[0]:.2f}")

            if len(num_pairs) >= 2:
                parts.append(f"max-min={max_pair[0] - min_pair[0]:.2f}")
                sorted_desc = sorted(num_pairs, key=lambda x: x[0], reverse=True)
                if label_col and label_col in columns:
                    l1 = str(sorted_desc[0][1].get(label_col, "")).strip()
                    l2 = str(sorted_desc[1][1].get(label_col, "")).strip()
                    parts.append(f"top1-top2={sorted_desc[0][0] - sorted_desc[1][0]:.2f} ({l1} vs {l2})")
                else:
                    parts.append(f"top1-top2={sorted_desc[0][0] - sorted_desc[1][0]:.2f}")

            if not non_summable:
                parts.append(f"sum={sum(num_vals):.2f}")
            else:
                parts.append("sum=KHÔNG_CỘNG_DỒN (cột tỷ lệ/TB/giá hoặc lặp theo kênh)")
            parts.append(f"avg={avg:.2f}")
            lines.append(f"- Cột số `{col}`: " + ", ".join(parts))
            continue

        str_vals = [str(v) for v in vals if str(v).strip()]
        if not str_vals:
            continue
        uniq_count = len(set(str_vals))
        top_items = Counter(str_vals).most_common(5)
        if uniq_count <= 25 or col.lower() in (
            "category",
            "channel",
            "status",
            "segment",
            "city",
            "warehouse_location",
        ):
            top_txt = ", ".join(f"{k} ({cnt})" for k, cnt in top_items)
            lines.append(f"- Cột phân loại `{col}`: {uniq_count} giá trị duy nhất; Top 5: {top_txt}")
        else:
            lines.append(f"- Cột `{col}`: {uniq_count} giá trị duy nhất")
    return "\n".join(lines)


def fallback_chart_config(columns: list[str], rows: list[dict], question: str) -> dict[str, str]:
    if len(rows) < 2 or len(columns) < 2:
        return {"type": "none", "label_col": "", "value_col": "", "title": ""}
    numeric_cols = [
        c
        for c in columns
        if not ID_COL_RE.search(c) and any(_is_number(r.get(c)) for r in rows)
    ]
    if not numeric_cols:
        return {"type": "none", "label_col": "", "value_col": "", "title": ""}
    text_cols = [c for c in columns if c not in numeric_cols and not ID_COL_RE.search(c)]
    label_col = _pick_label_col(columns, text_cols)
    value_col = numeric_cols[-1]
    chart_type = "line" if any(k in label_col.lower() for k in ("day", "date", "month", "ngay", "thang")) else "bar"
    return {"type": chart_type, "label_col": label_col, "value_col": value_col, "title": question[:80]}


def analyze_results(
    question: str,
    columns: list[str],
    masked_rows: list[dict[str, Any]],
    pii_masked: bool,
    sql: str = "",
    role: str = "",
) -> tuple[list[str], list[str], dict[str, str], str]:
    """Generate insights, follow-up questions, and chart config from PII-masked rows."""
    full_summary = _build_full_summary(columns, masked_rows)
    sql_note = f"\nSQL đã thực thi:\n{sql}\n" if sql else ""
    pii_note = (
        "\nLƯU Ý BẢO MẬT PII: Các giá trị như `***@***.com`, `093****831`, `P*** H***` là chuỗi che bảo mật của hệ thống, "
        "TUYỆT ĐỐI KHÔNG suy diễn rằng khách hàng dùng chung domain email hay cùng đầu số.\n"
        if pii_masked
        else ""
    )
    single_row_note = (
        "\nLƯU Ý KẾT QUẢ 1 DÒNG: Chỉ viết 1–2 gạch đầu dòng ngắn gọn, trực diện báo đúng con số; "
        "không viết câu sáo rỗng kiểu 'không thể xác định xu hướng' hay 'không có biến động'.\n"
        if len(masked_rows) <= 1
        else ""
    )
    user_prompt = (
        f"Câu hỏi: {question}\n"
        f"Các cột: {columns}\n"
        f"{sql_note}"
        f"Tóm tắt toàn bộ dữ liệu ({len(masked_rows)} dòng):\n{full_summary}\n\n"
        "LƯU Ý QUAN TRỌNG: Các con số tổng/tỷ lệ/min/max/hiệu toàn cục CHỈ được lấy từ phần Tóm tắt toàn bộ dữ liệu; "
        "tuyệt đối không suy diễn tỷ lệ toàn bộ từ 25 dòng mẫu, không tự nhẩm sai phép trừ, viết số theo chuẩn Việt Nam (vd 3.208.504.117,6 ₫), "
        "không in chữ '(null)' khi tổng hợp trả NULL, và không ghi chữ '(mẫu 25 dòng)' vào tiêu đề biểu đồ."
        f"{pii_note}{single_row_note}\n"
        f"Dữ liệu mẫu (25 dòng đầu):\n{json.dumps(masked_rows[:25], ensure_ascii=False)}"
    )
    insights: list[str] = []
    follow_ups: list[str] = []
    chart: dict[str, str] = {"type": "none", "label_col": "", "value_col": "", "title": ""}
    provider_used = ""
    need_chart_fallback = False

    try:
        raw, provider_used = call_llm(
            [
                {"role": "system", "content": ANALYZE_RESULTS_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            json_mode=True,
        )
        parsed = extract_json(raw)
        if isinstance(parsed.get("insights"), list):
            insights = [str(x) for x in parsed["insights"] if str(x).strip()]
        if isinstance(parsed.get("follow_ups"), list):
            follow_ups = [str(x).strip() for x in parsed["follow_ups"] if str(x).strip()][:3]
        raw_chart = parsed.get("chart")
        if isinstance(raw_chart, dict) and raw_chart.get("type") in ("bar", "line", "pie", "none"):
            ctype = raw_chart["type"]
            lcol = str(raw_chart.get("label_col", "") or "")
            vcol = str(raw_chart.get("value_col", "") or "")
            if ctype == "none":
                chart = {"type": "none", "label_col": "", "value_col": "", "title": ""}
            elif len(masked_rows) >= 2 and lcol in columns and vcol in columns:
                if ID_COL_RE.search(vcol):
                    chart = {"type": "none", "label_col": "", "value_col": "", "title": ""}
                else:
                    raw_title = str(raw_chart.get("title", question[:80]))
                    clean_title = re.sub(r"\s*\(mẫu\s+\d+\s+dòng\)", "", raw_title, flags=re.IGNORECASE).strip()
                    chart = {
                        "type": ctype,
                        "label_col": lcol,
                        "value_col": vcol,
                        "title": clean_title or question[:80],
                    }
            else:
                need_chart_fallback = True
        else:
            need_chart_fallback = True
    except Exception as exc:
        logger.warning("analyze_results LLM failed (%s); falling back.", exc)
        need_chart_fallback = True

    if need_chart_fallback and len(masked_rows) >= 2:
        chart = fallback_chart_config(columns, masked_rows, question)

    min_insights = 1 if len(masked_rows) <= 1 else 3
    if len(insights) < min_insights:
        if pii_masked:
            access_note = "Dữ liệu đã được kiểm soát quyền truy cập và che thông tin cá nhân (PII) theo vai trò."
        elif role.strip().lower() == "admin":
            access_note = "Dữ liệu hiển thị đầy đủ theo quyền Admin."
        else:
            access_note = "Kết quả truy vấn không chứa thông tin cá nhân (PII)."
        insights = [
            f"Truy vấn đã thực thi an toàn và trả về {len(masked_rows)} dòng dữ liệu.",
            f"Kết quả gồm {len(columns)} trường thông tin.",
            access_note,
        ]
    if len(follow_ups) < 3:
        defaults = [
            "So sánh chỉ số này theo từng kênh bán hàng trong tháng 11/2026",
            "Top 5 sản phẩm có doanh thu và lợi nhuận gộp cao nhất tháng 11/2026",
            "Kiểm tra các sản phẩm có tồn kho dưới ngưỡng đặt lại",
        ]
        for item in defaults:
            if len(follow_ups) >= 3:
                break
            if item not in follow_ups:
                follow_ups.append(item)
    return insights, follow_ups, chart, provider_used
