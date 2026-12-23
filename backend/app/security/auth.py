import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import Depends, Header, HTTPException

from backend.app.core.config import JWT_SECRET

PBKDF2_ITERATIONS = 200_000
JWT_ISSUER = "bizpulse-ai"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def hash_password(plain: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        plain.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(digest)}"


def verify_password(plain: str, stored: str) -> bool:
    try:
        scheme, iter_str, salt_b64, digest_b64 = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        if iterations <= 0:
            return False
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
    except Exception:
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        plain.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def create_access_token(
    email: str,
    role: str,
    full_name: str,
    expires_hours: int = 24,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": email,
        "email": email,
        "role": role,
        "full_name": full_name,
        "iss": JWT_ISSUER,
        "iat": now,
        "exp": now + int(expires_hours * 3600),
    }
    header_seg = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    payload_seg = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    signing_input = f"{header_seg}.{payload_seg}"
    signature = hmac.new(
        JWT_SECRET.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_b64url_encode(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    if not token or len(token) > 8192:
        raise ValueError("Invalid token")

    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token")

    header_seg, payload_seg, sig_seg = parts
    try:
        header = json.loads(_b64url_decode(header_seg).decode("utf-8"))
        if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise ValueError("Unsupported token header")

        signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
        expected_sig = hmac.new(
            JWT_SECRET.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        actual_sig = _b64url_decode(sig_seg)
    except Exception as exc:
        raise ValueError("Invalid token signature") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("Signature mismatch")

    try:
        claims = json.loads(_b64url_decode(payload_seg).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid token payload") from exc

    if not isinstance(claims, dict):
        raise ValueError("Invalid claims")
    if claims.get("iss") != JWT_ISSUER:
        raise ValueError("Invalid issuer")

    exp = claims.get("exp")
    if not isinstance(exp, int) or exp <= int(time.time()):
        raise ValueError("Token expired")

    email = claims.get("email") or claims.get("sub")
    role = claims.get("role")
    if not isinstance(email, str) or not email or role not in ("analyst", "admin"):
        raise ValueError("Missing required claims")

    return claims


def get_current_user(authorization: str | None = Header(default=None)) -> dict[str, str]:
    if not authorization or len(authorization) > 8192:
        raise HTTPException(
            status_code=401,
            detail="Thiếu hoặc sai định dạng Authorization Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=401,
            detail="Thiếu hoặc sai định dạng Authorization Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = decode_access_token(parts[1].strip())
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return {
        "email": str(claims["email"]),
        "role": str(claims["role"]),
        "full_name": str(claims.get("full_name", "")),
    }


def require_admin(user: dict[str, str] = Depends(get_current_user)) -> dict[str, str]:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=403,
            detail="Chỉ tài khoản Admin mới có quyền thực hiện thao tác này.",
        )
    return user
