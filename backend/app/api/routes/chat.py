"""Chat, SSE streaming, HITL approval, and session routes."""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from backend.app.agents.graph import (
    ApprovalNotFoundError,
    clear_session,
    run_phase_a,
    run_phase_b,
    stream_phase_a,
)
from backend.app.api.schemas import ApproveRequest, ChatRequest
from backend.app.security.auth import get_current_user
from backend.app.security.rate_limit import enforce_chat_rate_limit

router = APIRouter(prefix="/api", tags=["chat"])


def _format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat", dependencies=[Depends(enforce_chat_rate_limit)])
async def chat_endpoint(
    req: ChatRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Câu hỏi không được để trống.")
    try:
        return await asyncio.to_thread(
            run_phase_a,
            session_id=req.session_id,
            message=req.message.strip(),
            role=user["role"],
            user_email=user["email"],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý AI Agent: {e}") from e


@router.post("/chat/stream", dependencies=[Depends(enforce_chat_rate_limit)])
async def chat_stream_endpoint(
    req: ChatRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Câu hỏi không được để trống.")

    async def event_generator():
        queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def worker():
            try:
                for evt_type, payload in stream_phase_a(
                    session_id=req.session_id,
                    message=message,
                    role=user["role"],
                    user_email=user["email"],
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, (evt_type, payload))
            except Exception as exc:
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ("error", {"detail": f"Lỗi xử lý AI Agent: {exc}"}),
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        task = asyncio.create_task(asyncio.to_thread(worker))
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                evt_type, payload = item
                yield _format_sse(evt_type, payload)
        finally:
            await task

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/approve")
async def approve_endpoint(
    req: ApproveRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    try:
        return await asyncio.to_thread(
            run_phase_b,
            approval_id=req.approval_id,
            sql=req.sql,
            role=user["role"],
            approved=req.approved,
            user_email=user["email"],
        )
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi thực thi SQL: {e}") from e


@router.delete("/session/{session_id}")
def reset_session(
    session_id: str,
    user: dict[str, str] = Depends(get_current_user),
):
    clear_session(session_id, user["email"])
    return {"status": "cleared", "session_id": session_id}
