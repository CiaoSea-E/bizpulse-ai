"""BizPulse-AI FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.routes import auth, chat, feedback, glossary, health, logs
from backend.app.core.config import CORS_ORIGINS, PROJECT_ROOT
from backend.app.core.db import init_system_tables


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_system_tables()
    yield


app = FastAPI(title="BizPulse-AI API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def add_static_no_cache_header(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

FRONTEND_DIR = PROJECT_ROOT / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(logs.router)
app.include_router(feedback.router)
app.include_router(glossary.router)


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
