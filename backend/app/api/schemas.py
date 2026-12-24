"""Pydantic request and response schemas for BizPulse-AI API."""

from typing import Literal

from pydantic import BaseModel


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
