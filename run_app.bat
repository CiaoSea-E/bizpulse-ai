@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo Starting BizPulse-AI...
docker compose up -d
timeout /t 3 /nobreak > nul
python -m backend.app.rag.indexer
start "" http://localhost:8000
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
