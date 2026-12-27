"""Authentication routes."""

from fastapi import APIRouter, Depends

from backend.app.api.schemas import LoginRequest
from backend.app.security.auth import get_current_user
from backend.app.security.rate_limit import enforce_account_login_rate_limit, enforce_login_rate_limit
from backend.app.services.auth_service import authenticate_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", dependencies=[Depends(enforce_login_rate_limit)])
def login_endpoint(req: LoginRequest):
    enforce_account_login_rate_limit(req.email)
    return authenticate_user(req.email, req.password)


@router.get("/me")
def auth_me_endpoint(user: dict[str, str] = Depends(get_current_user)):
    return {
        "email": user["email"],
        "full_name": user.get("full_name", ""),
        "role": user["role"],
    }
