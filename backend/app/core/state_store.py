"""Stateless state store with dual backend: Redis (TTL) or PostgreSQL fallback."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from backend.app.core.config import (
    APPROVAL_TTL_SECONDS,
    REDIS_URL,
    SESSION_TTL_SECONDS,
)
from backend.app.core.db import rw_engine

logger = logging.getLogger(__name__)

MAX_SESSION_TURNS = 10
_SESSION_PREFIX = "bizpulse:session:"
_APPROVAL_PREFIX = "bizpulse:approval:"

_redis_client: Any = None
_redis_checked: bool = False


def _get_redis_client() -> Any | None:
    """Return a connected Redis client when REDIS_URL is configured and reachable."""
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    if not REDIS_URL or not REDIS_URL.strip():
        return None
    try:
        import redis  # type: ignore

        client = redis.Redis.from_url(REDIS_URL.strip(), decode_responses=True, socket_timeout=2)
        client.ping()
        _redis_client = client
        logger.info("StateStore connected to Redis backend.")
    except Exception as exc:
        logger.warning("Redis unavailable (%s); falling back to PostgreSQL state store.", exc)
        _redis_client = None
    return _redis_client


def reset_backend_cache() -> None:
    """Reset cached Redis connection state (useful for unit tests)."""
    global _redis_client, _redis_checked
    _redis_client = None
    _redis_checked = False


def get_backend_name() -> str:
    return "redis" if _get_redis_client() is not None else "postgres"


def cleanup_expired() -> int:
    """Delete expired rows from PostgreSQL session and pending approval tables."""
    removed = 0
    with rw_engine.begin() as conn:
        r1 = conn.execute(text("DELETE FROM app_sessions WHERE expires_at <= NOW()"))
        r2 = conn.execute(text("DELETE FROM app_pending_approvals WHERE expires_at <= NOW()"))
        removed += (r1.rowcount or 0) + (r2.rowcount or 0)
    return removed


def _save_session_list(
    session_id: str,
    turns: list[dict[str, Any]],
    ttl_seconds: int | None = None,
) -> None:
    ttl = max(1, int(SESSION_TTL_SECONDS if ttl_seconds is None else ttl_seconds))
    trimmed = turns[-MAX_SESSION_TURNS:]
    payload_str = json.dumps(trimmed, ensure_ascii=False)

    client = _get_redis_client()
    if client is not None:
        client.setex(f"{_SESSION_PREFIX}{session_id}", ttl, payload_str)
        return

    expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    with rw_engine.begin() as conn:
        conn.execute(text("DELETE FROM app_sessions WHERE expires_at <= NOW()"))
        conn.execute(
            text(
                """
                INSERT INTO app_sessions (session_id, messages, expires_at, updated_at)
                VALUES (:session_id, CAST(:messages AS jsonb), :expires_at, NOW())
                ON CONFLICT (session_id)
                DO UPDATE SET
                    messages = EXCLUDED.messages,
                    expires_at = EXCLUDED.expires_at,
                    updated_at = NOW()
                """
            ),
            {
                "session_id": session_id[:128],
                "messages": payload_str,
                "expires_at": expires_at,
            },
        )


def get_session(session_id: str) -> list[dict[str, Any]]:
    if not session_id:
        return []

    client = _get_redis_client()
    if client is not None:
        raw = client.get(f"{_SESSION_PREFIX}{session_id}")
        if not raw:
            return []
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    with rw_engine.begin() as conn:
        conn.execute(text("DELETE FROM app_sessions WHERE expires_at <= NOW()"))
        row = conn.execute(
            text(
                """
                SELECT messages
                FROM app_sessions
                WHERE session_id = :session_id AND expires_at > NOW()
                """
            ),
            {"session_id": session_id[:128]},
        ).fetchone()
    if not row or row[0] is None:
        return []
    messages = row[0]
    if isinstance(messages, str):
        try:
            messages = json.loads(messages)
        except Exception:
            return []
    return messages if isinstance(messages, list) else []


def append_session_turn(
    session_id: str,
    role: str,
    content: Any,
    ttl_seconds: int | None = None,
) -> None:
    """Append a turn to a session.

    Supports both:
    - Structured dict turns used by LangGraph (`role="turn"`, `content={question, sql, reply, summary}`)
    - Generic role/content entries (`{"role": role, "content": content}`)
    """
    if not session_id:
        return
    turns = get_session(session_id)
    if isinstance(content, dict) and "question" in content:
        entry = dict(content)
        if turns and turns[-1].get("question") == entry.get("question"):
            turns[-1] = entry
        else:
            turns.append(entry)
    else:
        turns.append({"role": role, "content": content})
    _save_session_list(session_id, turns, ttl_seconds=ttl_seconds)


def delete_session(session_id: str) -> None:
    if not session_id:
        return

    client = _get_redis_client()
    if client is not None:
        client.delete(f"{_SESSION_PREFIX}{session_id}")
        return

    with rw_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM app_sessions WHERE session_id = :session_id"),
            {"session_id": session_id[:128]},
        )


def save_approval(
    approval_id: str,
    payload: dict[str, Any],
    ttl_seconds: int | None = None,
) -> None:
    if not approval_id:
        return
    ttl = max(1, int(APPROVAL_TTL_SECONDS if ttl_seconds is None else ttl_seconds))
    payload_str = json.dumps(payload, ensure_ascii=False, default=str)

    client = _get_redis_client()
    if client is not None:
        client.setex(f"{_APPROVAL_PREFIX}{approval_id}", ttl, payload_str)
        return

    expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    with rw_engine.begin() as conn:
        conn.execute(text("DELETE FROM app_pending_approvals WHERE expires_at <= NOW()"))
        conn.execute(
            text(
                """
                INSERT INTO app_pending_approvals (approval_id, payload, expires_at, created_at)
                VALUES (:approval_id, CAST(:payload AS jsonb), :expires_at, NOW())
                ON CONFLICT (approval_id)
                DO UPDATE SET
                    payload = EXCLUDED.payload,
                    expires_at = EXCLUDED.expires_at
                """
            ),
            {
                "approval_id": approval_id[:128],
                "payload": payload_str,
                "expires_at": expires_at,
            },
        )


def get_approval(approval_id: str) -> dict[str, Any] | None:
    if not approval_id:
        return None

    client = _get_redis_client()
    if client is not None:
        raw = client.get(f"{_APPROVAL_PREFIX}{approval_id}")
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    with rw_engine.begin() as conn:
        conn.execute(text("DELETE FROM app_pending_approvals WHERE expires_at <= NOW()"))
        row = conn.execute(
            text(
                """
                SELECT payload
                FROM app_pending_approvals
                WHERE approval_id = :approval_id AND expires_at > NOW()
                """
            ),
            {"approval_id": approval_id[:128]},
        ).fetchone()
    if not row or row[0] is None:
        return None
    payload = row[0]
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return None
    return payload if isinstance(payload, dict) else None


def delete_approval(approval_id: str) -> None:
    if not approval_id:
        return

    client = _get_redis_client()
    if client is not None:
        client.delete(f"{_APPROVAL_PREFIX}{approval_id}")
        return

    with rw_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM app_pending_approvals WHERE approval_id = :approval_id"),
            {"approval_id": approval_id[:128]},
        )


def pop_approval(approval_id: str) -> dict[str, Any] | None:
    """Atomically claim an approval so it can be executed at most once."""
    if not approval_id:
        return None

    client = _get_redis_client()
    if client is not None:
        payload = client.getdel(f"{_APPROVAL_PREFIX}{approval_id}")
    else:
        with rw_engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    DELETE FROM app_pending_approvals
                    WHERE approval_id = :approval_id AND expires_at > NOW()
                    RETURNING payload
                    """
                ),
                {"approval_id": approval_id[:128]},
            ).fetchone()
        payload = row[0] if row else None

    if not payload:
        return None
    if isinstance(payload, (str, bytes)):
        try:
            payload = json.loads(payload)
        except Exception:
            return None
    return payload if isinstance(payload, dict) else None
