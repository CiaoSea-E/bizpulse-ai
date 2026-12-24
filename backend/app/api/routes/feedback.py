"""User feedback and RAG promotion routes."""

from fastapi import APIRouter, Depends

from backend.app.api.schemas import FeedbackRequest
from backend.app.security.auth import get_current_user
from backend.app.services.feedback_service import submit_feedback

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.post("")
def create_feedback(
    req: FeedbackRequest,
    user: dict[str, str] = Depends(get_current_user),
):
    return submit_feedback(
        log_id=req.log_id,
        question=req.question,
        sql=req.sql,
        rating=req.rating,
        promote_to_rag=req.promote_to_rag,
        user=user,
    )
