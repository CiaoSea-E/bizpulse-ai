"""Query audit log routes."""

from fastapi import APIRouter, Depends, Query

from backend.app.security.auth import get_current_user
from backend.app.services.log_service import get_query_log_items

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.get("")
def get_logs(
    limit: int = Query(default=50, ge=1, le=200),
    status: str = Query(default=""),
    user: dict[str, str] = Depends(get_current_user),
):
    return get_query_log_items(limit=limit, status=status, user=user)
