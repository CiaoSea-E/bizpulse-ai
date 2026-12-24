import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env", override=True)


def is_valid_key(val: str | None) -> bool:
    return bool(val and val.strip() and not val.strip().startswith("your_"))


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/bizpulse_db",
)
READ_ONLY_DATABASE_URL = os.getenv(
    "READ_ONLY_DATABASE_URL",
    "postgresql://bizpulse_readonly:readonly_password_2026@localhost:5432/bizpulse_db",
)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash")
COHERE_API_KEY = os.getenv("COHERE_API_KEY", "")

# Chi phí quét (bytes scanned & EXPLAIN Total Cost)
COST_WARN_BYTES = int(os.getenv("COST_WARN_BYTES", "500000"))
COST_WARN_COST = float(os.getenv("COST_WARN_COST", "5000.0"))
COST_MAX_BYTES = int(os.getenv("COST_MAX_BYTES", "5000000"))
COST_MAX_COST = float(os.getenv("COST_MAX_COST", "50000.0"))

# JWT Secret cho xác thực HS256 (stdlib Python)
INSECURE_JWT_SECRETS = {"", "bizpulse-ai-jwt-secret-2026-dev", "change_me_to_a_strong_random_secret"}


def resolve_jwt_secret(raw: str | None) -> str:
    """Never sign tokens with a secret that is published in this repository."""
    value = (raw or "").strip()
    if value not in INSECURE_JWT_SECRETS:
        return value
    logger.warning(
        "JWT_SECRET chưa được đặt hoặc còn là giá trị mẫu; dùng khóa ngẫu nhiên tạm thời. "
        "Mọi phiên đăng nhập sẽ mất hiệu lực khi khởi động lại và không dùng được với nhiều worker."
    )
    return secrets.token_hex(32)


JWT_SECRET = resolve_jwt_secret(os.getenv("JWT_SECRET"))

# Số lớp reverse proxy tin cậy phía trước app. 0 = bỏ qua X-Forwarded-For (client có thể giả mạo header này)
TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))

# Tạo 2 tài khoản demo có mật khẩu công khai; đặt false khi dùng với dữ liệu thật
SEED_DEMO_ACCOUNTS = os.getenv("SEED_DEMO_ACCOUNTS", "true").strip().lower() in ("1", "true", "yes")

# Stateless State Store (Redis tùy chọn, mặc định fallback sang PostgreSQL)
REDIS_URL = os.getenv("REDIS_URL", "")
SESSION_TTL_SECONDS = int(os.getenv("SESSION_TTL_SECONDS", "86400"))
APPROVAL_TTL_SECONDS = int(os.getenv("APPROVAL_TTL_SECONDS", "900"))

# CORS Origins (tuyệt đối không dùng "*" khi bật allow_credentials=True)
_raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000")
CORS_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip() and o.strip() != "*"]
if not CORS_ORIGINS:
    CORS_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000"]
