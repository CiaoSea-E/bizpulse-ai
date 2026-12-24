import os
from pathlib import Path

from dotenv import load_dotenv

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
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash")
COHERE_API_KEY = os.getenv("COHERE_API_KEY", "")

# Chi phí quét (bytes scanned & EXPLAIN Total Cost)
COST_WARN_BYTES = int(os.getenv("COST_WARN_BYTES", "500000"))
COST_WARN_COST = float(os.getenv("COST_WARN_COST", "5000.0"))
COST_MAX_BYTES = int(os.getenv("COST_MAX_BYTES", "5000000"))
COST_MAX_COST = float(os.getenv("COST_MAX_COST", "50000.0"))

# JWT Secret cho xác thực HS256 (stdlib Python)
JWT_SECRET = os.getenv("JWT_SECRET", "bizpulse-ai-jwt-secret-2026-dev")

# Stateless State Store (Redis tùy chọn, mặc định fallback sang PostgreSQL)
REDIS_URL = os.getenv("REDIS_URL", "")
SESSION_TTL_SECONDS = int(os.getenv("SESSION_TTL_SECONDS", "86400"))
APPROVAL_TTL_SECONDS = int(os.getenv("APPROVAL_TTL_SECONDS", "900"))

# CORS Origins (tuyệt đối không dùng "*" khi bật allow_credentials=True)
_raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000")
CORS_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip() and o.strip() != "*"]
if not CORS_ORIGINS:
    CORS_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000"]
