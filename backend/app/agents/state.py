"""State definitions for the BizPulse-AI LangGraph workflow."""

from typing import TypedDict


class AgentState(TypedDict, total=False):
    session_id: str
    question: str
    role: str
    history_text: str
    intent: str
    response_message: str
    schemas: list[str]
    glossary: list[str]
    few_shots: list[str]
    retrieved_sources: list[str]
    sql: str
    explanation_vi: str
    estimated_rows: int
    estimated_bytes: int
    total_cost: float
    cost_status: str
    cost_warning_vi: str
    cost_blocked: bool
    error_msg: str
    retry_count: int
    provider_used: str
    intent_provider: str
    schema_count: int
    glossary_count: int
    fewshot_count: int
    status: str
    approval_id: str
    t_intent_ms: int
    t_rag_ms: int
    t_sql_ms: int
    t_guard_ms: int
    t_explain_ms: int
    guard_blocked_reason: str
