"""Health check route."""

from fastapi import APIRouter

from backend.app.services.health_service import get_health_status

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check():
    return get_health_status()
