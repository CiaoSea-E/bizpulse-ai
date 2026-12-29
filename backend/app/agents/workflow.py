"""LangGraph workflow orchestration for BizPulse-AI Phase A and Phase B."""

import hashlib
import logging
import time
from typing import Any

from langgraph.graph import END, StateGraph

from backend.app.agents.nodes import (
    analyze_results,
    classify_intent_node,
    cost_block_message,
    generate_sql_node,
    repair_sql_node,
    retrieve_context_node,
    sanitize_explain_error_vi,
    save_turn,
    validate_and_explain_node,
)
from backend.app.agents.state import AgentState
from backend.app.agents.trace import (
    calc_total_ms,
    clip_text,
    format_bytes_vi,
    init_trace,
    set_step,
)
from backend.app.core.db import execute_readonly_query, insert_query_log, run_explain
from backend.app.core.state_store import delete_session, get_approval, get_session, pop_approval, save_approval
from backend.app.security.pii_masker import mask_rows
from backend.app.security.sql_guard import reads_customer_pii, validate_and_sanitize_sql


class ApprovalNotFoundError(LookupError):
    """The approval does not exist, expired, was already used, or belongs to another user."""


APPROVAL_NOT_FOUND_MSG = "Phiên duyệt không tồn tại, đã hết hạn hoặc đã được sử dụng. Vui lòng đặt lại câu hỏi."
logger = logging.getLogger(__name__)


def _format_provider_short(provider: str) -> str:
    p = (provider or "").strip().lower()
    if p.startswith("gemini"):
        return "Gemini"
    if p.startswith("groq"):
        return "Groq"
    return "LLM"


def _format_rag_detail(state_or_update: dict[str, Any]) -> str:
    schema_n = state_or_update.get("schema_count")
    if schema_n is None:
        schema_n = len(state_or_update.get("schemas") or [])
    glossary_n = state_or_update.get("glossary_count")
    if glossary_n is None:
        glossary_n = len(state_or_update.get("glossary") or [])
    fewshot_n = state_or_update.get("fewshot_count")
    if fewshot_n is None:
        fewshot_n = len(state_or_update.get("few_shots") or [])
    return f"{int(schema_n)} bảng + {int(glossary_n)} KPI + {int(fewshot_n)} mẫu Few-shot (pgvector + RRF)"


def _scoped_session_id(session_id: str, user_email: str) -> str:
    """Bind a client-supplied session id to its owner so users cannot read or clear each other's history."""
    if not session_id:
        return ""
    owner = hashlib.sha256(user_email.strip().lower().encode("utf-8")).hexdigest()[:12]
    return f"{owner}:{session_id}"


def _get_history_text(session_id: str) -> str:
    turns = get_session(session_id)[-5:]
    if not turns:
        return "Chưa có lịch sử hội thoại."
    lines = []
    for t in turns:
        lines.append(f"User: {t.get('question', '')}")
        if t.get("sql"):
            lines.append(f"SQL: {t['sql']}")
        if t.get("summary"):
            lines.append(f"Summary: {clip_text(t['summary'], 200)}")
        elif t.get("reply"):
            lines.append(f"Assistant: {clip_text(t['reply'], 200)}")
    return "\n".join(lines)


def clear_session(session_id: str, user_email: str) -> None:
    delete_session(_scoped_session_id(session_id, user_email))


def _route_after_intent(state: AgentState) -> str:
    return "retrieve_context" if state.get("intent") == "valid_sql" else END


def _route_after_validate(state: AgentState) -> str:
    if state.get("cost_blocked") or not state.get("error_msg"):
        return END
    return "repair_sql" if state.get("retry_count", 0) < 3 else END


def _build_phase_a_graph():
    builder = StateGraph(AgentState)
    builder.add_node("classify_intent", classify_intent_node)
    builder.add_node("retrieve_context", retrieve_context_node)
    builder.add_node("generate_sql", generate_sql_node)
    builder.add_node("validate_and_explain", validate_and_explain_node)
    builder.add_node("repair_sql", repair_sql_node)

    builder.set_entry_point("classify_intent")
    builder.add_conditional_edges(
        "classify_intent",
        _route_after_intent,
        {"retrieve_context": "retrieve_context", END: END},
    )
    builder.add_edge("retrieve_context", "generate_sql")
    builder.add_edge("generate_sql", "validate_and_explain")
    builder.add_conditional_edges(
        "validate_and_explain",
        _route_after_validate,
        {"repair_sql": "repair_sql", END: END},
    )
    builder.add_edge("repair_sql", "validate_and_explain")
    return builder.compile()


PHASE_A_GRAPH = _build_phase_a_graph()


def _finalize_phase_a(
    final_state: dict[str, Any],
    *,
    session_id: str,
    message: str,
    role: str,
    user_email: str,
) -> dict[str, Any]:

    trace = init_trace()
    t_intent = final_state.get("t_intent_ms", 0)
    provider = final_state.get("provider_used", "")
    intent_provider = final_state.get("intent_provider") or provider
    intent_lbl = _format_provider_short(intent_provider)
    intent = final_state.get("intent", "valid_sql")
    status = final_state.get("status")

    if status in ("clarify", "out_of_scope") or (status == "blocked" and not final_state.get("cost_blocked")):
        step_status = "clarify" if status == "clarify" else ("skipped" if status == "out_of_scope" else "blocked")
        detail = (
            f"Nhận diện: ambiguous ({intent_lbl})"
            if status == "clarify"
            else ("Ngoài phạm vi bán lẻ" if status == "out_of_scope" else "Nhận diện: unsafe_sql (Đã chặn)")
        )
        set_step(trace, "classify_intent", step_status, t_intent, detail)
        total_ms = calc_total_ms(trace)
        log_id = insert_query_log(
            user_email=user_email, role=role, session_id=session_id,
            question=message, status=status, duration_ms=total_ms,
        )
        return {
            "status": status, "intent": intent,
            "message": final_state.get("response_message", ""),
            "provider_used": provider, "trace": trace, "total_ms": total_ms, "log_id": log_id,
        }

    set_step(trace, "classify_intent", "done", t_intent, f"Nhận diện: {intent} ({intent_lbl})")
    set_step(trace, "hybrid_rag", "done", final_state.get("t_rag_ms", 0), _format_rag_detail(final_state))
    retries_for_label = int(final_state.get("retry_count", 0) or 0)
    sql_model_detail = f"Model: {provider or 'groq'}"
    if retries_for_label > 0:
        sql_model_detail += f" (tự sửa lần {retries_for_label})"
    set_step(trace, "generate_sql", "done", final_state.get("t_sql_ms", 0), sql_model_detail)

    if final_state.get("guard_blocked_reason"):
        set_step(trace, "sql_guard", "blocked", final_state.get("t_guard_ms", 0), f"Đã chặn: {final_state['guard_blocked_reason']}")
        total_ms = calc_total_ms(trace)
        log_id = insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=message,
            generated_sql=final_state.get("sql", ""), status="blocked", duration_ms=total_ms,
        )
        return {
            "status": "error", "message": final_state.get("error_msg", ""),
            "sql": final_state.get("sql", ""), "provider_used": provider,
            "retries": final_state.get("retry_count", 0), "trace": trace,
            "total_ms": total_ms, "log_id": log_id,
        }

    set_step(trace, "sql_guard", "done", final_state.get("t_guard_ms", 0), "An toàn (SELECT, LIMIT ≤ 500)")

    est_rows = final_state.get("estimated_rows", 0)
    est_bytes = final_state.get("estimated_bytes", 0)
    total_cost = final_state.get("total_cost", 0.0)
    if final_state.get("cost_blocked"):
        warn_msg = final_state.get("cost_warning_vi", "")
        set_step(trace, "pg_explain", "blocked", final_state.get("t_explain_ms", 0), warn_msg)
        total_ms = calc_total_ms(trace)
        log_id = insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=message,
            generated_sql=final_state.get("sql", ""), status="blocked",
            estimated_rows=est_rows, estimated_bytes=est_bytes, duration_ms=total_ms,
        )
        return {
            "status": "blocked", "message": warn_msg, "sql": final_state.get("sql", ""),
            "estimated_rows": est_rows, "estimated_bytes": est_bytes, "total_cost": total_cost,
            "cost_status": "blocked", "cost_warning_vi": warn_msg, "provider_used": provider,
            "retries": final_state.get("retry_count", 0), "trace": trace,
            "total_ms": total_ms, "log_id": log_id,
        }

    if status == "awaiting_approval":
        cost_status = final_state.get("cost_status", "normal")
        cost_warning_vi = final_state.get("cost_warning_vi", "")
        retries = final_state.get("retry_count", 0)
        explain_detail = f"Hợp lệ (~{est_rows} dòng • ~{format_bytes_vi(est_bytes)} • Cost {total_cost:.1f})"
        if retries > 0:
            explain_detail += f" • {retries} lần tự sửa"
        set_step(trace, "pg_explain", "done", final_state.get("t_explain_ms", 0), explain_detail)
        set_step(trace, "hitl_gate", "waiting", 0, "Đang tạm dừng chờ bạn xem/sửa & bấm Duyệt")
        set_step(trace, "db_execute", "idle", 0, "Chờ duyệt HITL")
        set_step(trace, "pii_and_ai", "idle", 0, "Chờ dữ liệu thực thi")

        approval_id = final_state["approval_id"]
        save_approval(
            approval_id,
            {
                "session_id": session_id, "user_email": user_email, "question": message,
                "sql": final_state["sql"], "explanation_vi": final_state.get("explanation_vi", ""),
                "estimated_rows": est_rows, "estimated_bytes": est_bytes, "total_cost": total_cost,
                "cost_status": cost_status, "cost_warning_vi": cost_warning_vi,
                "retrieved_sources": final_state.get("retrieved_sources", []),
                "provider_used": provider, "retries": retries, "trace": trace,
            },
        )
        save_turn(session_id, message, sql=final_state["sql"], summary=final_state.get("explanation_vi", ""))
        return {
            "status": "awaiting_approval", "approval_id": approval_id, "sql": final_state["sql"],
            "explanation_vi": final_state.get("explanation_vi", ""), "estimated_rows": est_rows,
            "estimated_bytes": est_bytes, "total_cost": total_cost, "cost_status": cost_status,
            "cost_warning_vi": cost_warning_vi, "retrieved_sources": final_state.get("retrieved_sources", []),
            "provider_used": provider, "retries": retries, "trace": trace, "total_ms": calc_total_ms(trace),
        }

    set_step(trace, "pg_explain", "error", final_state.get("t_explain_ms", 0), final_state.get("error_msg", "EXPLAIN thất bại"))
    total_ms = calc_total_ms(trace)
    log_id = insert_query_log(
        user_email=user_email,
        role=role,
        session_id=session_id,
        question=message,
        generated_sql=final_state.get("sql", ""),
        status="error",
        duration_ms=total_ms,
    )
    return {
        "status": "error",
        "message": final_state.get("error_msg", "Không thể tạo truy vấn SQL hợp lệ sau 3 lần thử."),
        "sql": final_state.get("sql", ""),
        "provider_used": provider,
        "retries": final_state.get("retry_count", 0),
        "trace": trace,
        "total_ms": total_ms,
        "log_id": log_id,
    }


def _emit_step_events(node_name: str, update: dict[str, Any]) -> list[dict[str, Any]]:
    if node_name == "classify_intent":
        intent = update.get("intent", "valid_sql")
        status = update.get("status")
        t_ms = update.get("t_intent_ms", 0)
        intent_lbl = _format_provider_short(update.get("intent_provider") or update.get("provider_used", ""))
        if status == "clarify":
            return [{"step_id": "classify_intent", "status": "clarify", "duration_ms": t_ms, "detail": f"Nhận diện: ambiguous ({intent_lbl})"}]
        if status == "out_of_scope":
            return [{"step_id": "classify_intent", "status": "skipped", "duration_ms": t_ms, "detail": "Ngoài phạm vi bán lẻ"}]
        if status == "blocked":
            return [{"step_id": "classify_intent", "status": "blocked", "duration_ms": t_ms, "detail": "Nhận diện: unsafe_sql (Đã chặn)"}]
        return [{"step_id": "classify_intent", "status": "done", "duration_ms": t_ms, "detail": f"Nhận diện: {intent} ({intent_lbl})"}]
    if node_name == "retrieve_context":
        return [{"step_id": "hybrid_rag", "status": "done", "duration_ms": update.get("t_rag_ms", 0), "detail": _format_rag_detail(update)}]
    if node_name == "generate_sql":
        return [{"step_id": "generate_sql", "status": "done", "duration_ms": update.get("t_sql_ms", 0), "detail": f"Model: {update.get('provider_used') or 'groq'}"}]
    if node_name == "repair_sql":
        retries = int(update.get("retry_count", 1) or 1)
        prov = update.get("provider_used") or ""
        detail = f"Model: {prov} (tự sửa lần {retries})" if prov else f"Đã tự sửa SQL (lần {retries})"
        return [{"step_id": "generate_sql", "status": "done", "duration_ms": update.get("t_sql_ms", 0), "detail": detail}]
    if node_name == "validate_and_explain":
        events: list[dict[str, Any]] = []
        if update.get("guard_blocked_reason"):
            return [{"step_id": "sql_guard", "status": "blocked", "duration_ms": update.get("t_guard_ms", 0), "detail": f"Đã chặn: {update['guard_blocked_reason']}"}]
        events.append({"step_id": "sql_guard", "status": "done", "duration_ms": update.get("t_guard_ms", 0), "detail": "An toàn (SELECT, LIMIT ≤ 500)"})
        if update.get("cost_blocked"):
            events.append({"step_id": "pg_explain", "status": "blocked", "duration_ms": update.get("t_explain_ms", 0), "detail": update.get("cost_warning_vi", "")})
        elif update.get("status") == "awaiting_approval":
            events.append({"step_id": "pg_explain", "status": "done", "duration_ms": update.get("t_explain_ms", 0), "detail": f"Hợp lệ (~{update.get('estimated_rows', 0)} dòng • ~{format_bytes_vi(update.get('estimated_bytes', 0))} • Cost {update.get('total_cost', 0.0):.1f})"})
            events.append({"step_id": "hitl_gate", "status": "waiting", "duration_ms": 0, "detail": "Đang tạm dừng chờ bạn xem/sửa & bấm Duyệt"})
        elif update.get("error_msg"):
            events.append({"step_id": "pg_explain", "status": "error", "duration_ms": update.get("t_explain_ms", 0), "detail": update.get("error_msg", "")})
        return events
    return []


def stream_phase_a(
    session_id: str,
    message: str,
    role: str = "analyst",
    user_email: str = "",
):
    """Yield real-time ('step', step_dict) events and a final ('result', payload) event."""
    session_id = _scoped_session_id(session_id, user_email)
    state: dict[str, Any] = {
        "session_id": session_id,
        "question": message,
        "role": role,
        "history_text": _get_history_text(session_id),
        "retry_count": 0,
    }
    yield ("step", {"step_id": "classify_intent", "status": "running", "duration_ms": 0, "detail": "Đang phân loại ý định..."})
    for chunk in PHASE_A_GRAPH.stream(state, stream_mode="updates"):
        for node_name, update in chunk.items():
            if not isinstance(update, dict):
                continue
            state.update(update)
            for evt in _emit_step_events(node_name, update):
                yield ("step", evt)
            if node_name == "classify_intent" and update.get("intent") == "valid_sql":
                yield ("step", {"step_id": "hybrid_rag", "status": "running", "duration_ms": 0, "detail": "Đang truy xuất Hybrid RAG..."})
            elif node_name == "retrieve_context":
                yield ("step", {"step_id": "generate_sql", "status": "running", "duration_ms": 0, "detail": "Đang sinh SQL..."})
            elif node_name in ("generate_sql", "repair_sql"):
                yield ("step", {"step_id": "sql_guard", "status": "running", "duration_ms": 0, "detail": "Đang kiểm duyệt sqlglot AST..."})
            elif node_name == "validate_and_explain" and update.get("error_msg") and not update.get("cost_blocked") and state.get("retry_count", 0) < 3:
                next_retry = int(state.get("retry_count", 0) or 0) + 1
                yield ("step", {"step_id": "generate_sql", "status": "running", "duration_ms": state.get("t_sql_ms", 0), "detail": f"Đang tự sửa SQL (lần {next_retry})..."})

    result = _finalize_phase_a(state, session_id=session_id, message=message, role=role, user_email=user_email)
    yield ("result", result)


def run_phase_a(
    session_id: str,
    message: str,
    role: str = "analyst",
    user_email: str = "",
) -> dict[str, Any]:
    session_id = _scoped_session_id(session_id, user_email)
    final_state = PHASE_A_GRAPH.invoke(
        {
            "session_id": session_id,
            "question": message,
            "role": role,
            "history_text": _get_history_text(session_id),
            "retry_count": 0,
        }
    )
    return _finalize_phase_a(final_state, session_id=session_id, message=message, role=role, user_email=user_email)


def run_phase_b(
    approval_id: str,
    sql: str,
    role: str = "analyst",
    approved: bool = True,
    user_email: str = "",
) -> dict[str, Any]:
    pending = get_approval(approval_id)
    if pending is None or pending.get("user_email", "") != user_email:
        raise ApprovalNotFoundError(APPROVAL_NOT_FOUND_MSG)
    session_id = pending["session_id"]
    question = pending["question"]
    est_rows = int(pending.get("estimated_rows", 0))
    est_bytes = int(pending.get("estimated_bytes", 0))
    trace = pending.get("trace") or init_trace()

    if not approved:
        if pop_approval(approval_id) is None:
            raise ApprovalNotFoundError(APPROVAL_NOT_FOUND_MSG)
        set_step(trace, "hitl_gate", "skipped", 0, "Người dùng đã hủy")
        set_step(trace, "db_execute", "skipped", 0, "Đã hủy")
        set_step(trace, "pii_and_ai", "skipped", 0, "Đã hủy")
        total_ms = calc_total_ms(trace)
        log_id = insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=question,
            generated_sql=sql, status="cancelled", estimated_rows=est_rows,
            estimated_bytes=est_bytes, duration_ms=total_ms,
        )
        return {"status": "cancelled", "message": "Đã hủy thực thi truy vấn SQL.", "trace": trace, "total_ms": total_ms, "log_id": log_id}

    set_step(trace, "hitl_gate", "done", 0, "Người dùng đã phê duyệt SQL")
    is_safe, sanitized_sql, reason = validate_and_sanitize_sql(sql)
    if not is_safe:
        insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=question,
            generated_sql=sql, status="blocked", estimated_rows=est_rows,
            estimated_bytes=est_bytes, duration_ms=calc_total_ms(trace),
        )
        raise ValueError(reason)

    # SQL có thể đã được người dùng sửa sau Phase A nên phải ước lượng lại chi phí.
    plan = run_explain(sanitized_sql, role=role)
    if not plan["ok"]:
        logger.warning("EXPLAIN failed during /api/approve for %s: %s", user_email, plan["error"])
        raise ValueError(sanitize_explain_error_vi(plan["error"]))
    est_rows, est_bytes = plan["estimated_rows"], plan["estimated_bytes"]
    cost_reason = cost_block_message(est_bytes, plan["total_cost"])
    if cost_reason:
        insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=question,
            generated_sql=sanitized_sql, status="blocked", estimated_rows=est_rows,
            estimated_bytes=est_bytes, duration_ms=calc_total_ms(trace),
        )
        raise ValueError(cost_reason)

    # Chỉ tiêu thụ phiên duyệt khi SQL đã hợp lệ, để người dùng sửa và duyệt lại được nếu bị chặn.
    if pop_approval(approval_id) is None:
        raise ApprovalNotFoundError(APPROVAL_NOT_FOUND_MSG)

    t0_db = time.perf_counter()
    try:
        columns, rows = execute_readonly_query(sanitized_sql, role=role)
    except Exception:
        save_approval(approval_id, pending)
        raise
    set_step(trace, "db_execute", "done", int((time.perf_counter() - t0_db) * 1000), f"Trả về {len(rows)} dòng")

    t0_ai = time.perf_counter()
    # Database đã che PII cho Analyst; mask_rows là lớp phòng thủ thứ hai theo tên cột.
    masked_rows, pii_masked = mask_rows(columns, rows, role)
    if role.strip().lower() != "admin":
        pii_masked = pii_masked or reads_customer_pii(sanitized_sql)
    if len(masked_rows) == 0:
        empty_msg = "Không tìm thấy dữ liệu nào khớp với yêu cầu trong cơ sở dữ liệu (sản phẩm hoặc điều kiện bạn tìm hiện không có trong hệ thống)."
        mode_lbl = "Che PII: BẬT (Analyst)" if role.strip().lower() != "admin" else "Chế độ Admin (Đầy đủ)"
        set_step(trace, "pii_and_ai", "done", int((time.perf_counter() - t0_ai) * 1000), f"{mode_lbl} • 0 dòng")
        save_turn(session_id, question, sql=sanitized_sql, summary=f"0 dòng: {empty_msg}")
        total_ms = calc_total_ms(trace)
        log_id = insert_query_log(
            user_email=user_email, role=role, session_id=session_id, question=question,
            generated_sql=sanitized_sql, status="completed", estimated_rows=est_rows,
            estimated_bytes=est_bytes, row_count=0, duration_ms=total_ms, pii_masked=False,
        )
        return {
            "status": "completed", "question": question, "sql": sanitized_sql, "columns": columns,
            "rows": [], "row_count": 0, "pii_masked": False, "insights": [empty_msg],
            "follow_ups": [
                "Xem toàn bộ danh mục sản phẩm hiện có trong hệ thống",
                "Top 5 sản phẩm bán chạy nhất tháng 11/2026",
                "Liệt kê các sản phẩm sắp hết tồn kho dưới ngưỡng đặt lại",
            ],
            "chart": {"type": "none", "label_col": "", "value_col": "", "title": ""},
            "provider_used": "", "trace": trace, "total_ms": total_ms, "log_id": log_id,
        }

    insights, follow_ups, chart, provider_used = analyze_results(
        question, columns, masked_rows, pii_masked, sql=sanitized_sql, role=role
    )
    pii_lbl = "Chế độ Admin (Đầy đủ)" if role.strip().lower() == "admin" else ("Che PII: BẬT (Analyst)" if pii_masked else "Analyst (Không có PII)")
    set_step(trace, "pii_and_ai", "done", int((time.perf_counter() - t0_ai) * 1000), f"{pii_lbl} • {len(insights)} nhận xét • Biểu đồ: {chart['type']}")
    save_turn(session_id, question, sql=sanitized_sql, summary=f"Trả về {len(masked_rows)} dòng. {insights[0] if insights else ''}".strip())
    total_ms = calc_total_ms(trace)
    log_id = insert_query_log(
        user_email=user_email, role=role, session_id=session_id, question=question,
        generated_sql=sanitized_sql, status="completed", estimated_rows=est_rows,
        estimated_bytes=est_bytes, row_count=len(masked_rows), duration_ms=total_ms, pii_masked=pii_masked,
    )
    return {
        "status": "completed", "question": question, "sql": sanitized_sql, "columns": columns,
        "rows": masked_rows, "row_count": len(masked_rows), "pii_masked": pii_masked,
        "insights": insights, "follow_ups": follow_ups, "chart": chart,
        "provider_used": provider_used, "trace": trace, "total_ms": total_ms, "log_id": log_id,
    }
