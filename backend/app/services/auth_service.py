"""Authentication business logic."""

from fastapi import HTTPException

from backend.app.repositories.auth_repo import get_user_by_email
from backend.app.security.auth import create_access_token, verify_password


def authenticate_user(email: str, password: str) -> dict:
    email_input = email.strip().lower()
    if not email_input or not password:
        raise HTTPException(status_code=400, detail="Vui lòng nhập đầy đủ email và mật khẩu.")

    row = get_user_by_email(email_input)
    if not row or not verify_password(password, row[2]):
        raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không đúng.")

    user_email, full_name, _, role = row
    display_name = full_name or user_email
    token = create_access_token(email=user_email, role=role, full_name=display_name)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "email": user_email,
            "full_name": display_name,
            "role": role,
        },
    }
