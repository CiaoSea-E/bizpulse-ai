import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.db import init_system_tables, ro_engine  # noqa: E402
from backend.app.core.state_store import (  # noqa: E402
    append_session_turn,
    cleanup_expired,
    delete_approval,
    delete_session,
    get_approval,
    get_session,
    pop_approval,
    save_approval,
)


@pytest.fixture(autouse=True, scope="module")
def _ensure_tables():
    init_system_tables()


def test_session_save_read_delete():
    sid = f"pytest-sess-{uuid.uuid4()}"
    try:
        assert get_session(sid) == []
        append_session_turn(sid, "turn", {"question": "Doanh thu T11?", "sql": "SELECT 1", "reply": "", "summary": "OK"})
        turns = get_session(sid)
        assert len(turns) == 1
        assert turns[0]["question"] == "Doanh thu T11?"

        # Updating same consecutive question replaces last turn
        append_session_turn(sid, "turn", {"question": "Doanh thu T11?", "sql": "SELECT 2", "reply": "", "summary": "Updated"})
        turns = get_session(sid)
        assert len(turns) == 1
        assert turns[0]["sql"] == "SELECT 2"

        delete_session(sid)
        assert get_session(sid) == []
    finally:
        delete_session(sid)


def test_session_caps_at_10_turns():
    sid = f"pytest-cap-{uuid.uuid4()}"
    try:
        for i in range(12):
            append_session_turn(sid, "turn", {"question": f"Q{i}", "sql": "", "reply": "", "summary": f"S{i}"})
        turns = get_session(sid)
        assert len(turns) == 10
        assert turns[0]["question"] == "Q2"
        assert turns[-1]["question"] == "Q11"
    finally:
        delete_session(sid)


def test_session_generic_role_content():
    sid = f"pytest-role-{uuid.uuid4()}"
    try:
        append_session_turn(sid, "user", "Xin chào")
        append_session_turn(sid, "assistant", "Chào bạn!")
        turns = get_session(sid)
        assert len(turns) == 2
        assert turns[0] == {"role": "user", "content": "Xin chào"}
        assert turns[1] == {"role": "assistant", "content": "Chào bạn!"}
    finally:
        delete_session(sid)


def test_session_ttl_expiry():
    sid = f"pytest-ttl-{uuid.uuid4()}"
    try:
        append_session_turn(sid, "user", "Sắp hết hạn", ttl_seconds=1)
        assert len(get_session(sid)) == 1
        time.sleep(1.3)
        assert get_session(sid) == []
    finally:
        delete_session(sid)


def test_approval_save_get_pop_delete():
    aid = f"pytest-appr-{uuid.uuid4()}"
    try:
        assert get_approval(aid) is None
        save_approval(aid, {"question": "Top 5 SP", "sql": "SELECT 1 LIMIT 5", "estimated_rows": 5})
        got = get_approval(aid)
        assert got is not None
        assert got["question"] == "Top 5 SP"
        assert got["estimated_rows"] == 5

        popped = pop_approval(aid)
        assert popped is not None
        assert popped["sql"] == "SELECT 1 LIMIT 5"
        assert get_approval(aid) is None

        save_approval(aid, {"question": "Delete test"})
        delete_approval(aid)
        assert get_approval(aid) is None
    finally:
        delete_approval(aid)


def test_approval_ttl_expiry():
    aid = f"pytest-appr-ttl-{uuid.uuid4()}"
    try:
        save_approval(aid, {"question": "Expiring"}, ttl_seconds=1)
        assert get_approval(aid) is not None
        time.sleep(1.3)
        assert get_approval(aid) is None
        cleanup_expired()
    finally:
        delete_approval(aid)


def test_readonly_revoked_on_state_tables():
    for table in ("app_sessions", "app_pending_approvals"):
        with pytest.raises(ProgrammingError):
            with ro_engine.connect() as conn:
                conn.execute(text(f"SELECT 1 FROM {table} LIMIT 1"))
