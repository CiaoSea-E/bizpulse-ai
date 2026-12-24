# BizPulse-AI — Trợ lý Phân tích Dữ liệu Bán lẻ & TMĐT (NL2SQL + Hybrid RAG + HITL)

BizPulse-AI là ứng dụng web phân tích dữ liệu bán lẻ SME bằng tiếng Việt tự nhiên, sử dụng **FastAPI**, **LangGraph**, **PostgreSQL (`pgvector` + `tsvector` Hybrid RAG)**, kiểm duyệt bảo mật **sqlglot AST**, **Human-in-the-Loop (HITL)**, che **PII theo vai trò (Analyst / Admin)** và giao diện **ES Modules + Tailwind CSS + Chart.js**.

---

## Quickstart (cho cả người và AI Agent)

### 1. Tạo môi trường ảo `.venv` & cài đặt thư viện

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

**macOS / Linux (Bash):**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
```

Sau đó mở `.env` và điền `GROQ_API_KEY` (bắt buộc để chạy LLM) và `JWT_SECRET` (khuyến nghị đổi khi deploy). `GEMINI_API_KEY` và `REDIS_URL` là tùy chọn (nếu để trống hệ thống tự fallback sang feature hashing 768 chiều và PostgreSQL state store).

### 2. Khởi động PostgreSQL kèm `pgvector` bằng Docker

```bash
docker compose up -d postgres
```

Lệnh này tự động khởi tạo `bizpulse_db` (`pgvector/pgvector:pg16`, cổng `5432`), nạp `database/schema.sql`, tạo role chỉ đọc `bizpulse_readonly`, và `REVOKE ALL` quyền truy cập của `bizpulse_readonly` trên các bảng nội bộ (`users`, `app_sessions`, `app_pending_approvals`).

*(Tùy chọn)* Nếu muốn dùng Redis cho session/HITL:
```bash
docker compose up -d redis
```
và đặt `REDIS_URL=redis://localhost:6379/0` trong `.env`.

### 3. Nạp dữ liệu mẫu (10.000 bản ghi), lập chỉ mục Hybrid RAG & đồng bộ migration

```bash
python database/seed_data.py
python -m backend.app.rag.indexer
alembic upgrade head
```

### 4. Chạy server FastAPI ở cổng `8000`

```bash
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Mở trình duyệt tại: **http://localhost:8000/**

### 5. Tài khoản đăng nhập demo

| Vai trò | Email | Mật khẩu | Quyền hạn |
| :--- | :--- | :--- | :--- |
| **Admin** | `admin@bizpulse.vn` | `admin123` | Xem dữ liệu đầy đủ (không che PII), quản lý Từ điển chỉ số, lưu mẫu RAG, xem toàn bộ Audit Log |
| **Analyst** | `analyst@bizpulse.vn` | `analyst123` | Tự động che PII (`full_name`, `email`, `phone`) trên bảng/CSV/nhận xét AI, xem Audit Log của bản thân |

*(Hai tài khoản này được tự động tạo khi server khởi động qua `init_system_tables()`.)*

---

## Kiểm thử & Chất lượng mã nguồn

```bash
# Kiểm tra lint
ruff check backend tests scripts

# Chạy toàn bộ Unit Test (bảo mật SQL, PII, JWT, state store, rate limit, AI summary)
pytest -v

# Chạy kiểm thử E2E thật (yêu cầu server đang chạy trên cổng 8000)
python scripts/test_e2e_live.py
```

---

## Cấu trúc thư mục chính

```text
bizpulse-ai/
├── docker-compose.yml        # PostgreSQL 16 (pgvector) + Redis 7 (tùy chọn)
├── .env.example              # Mẫu biến môi trường
├── alembic/ & alembic.ini    # Database migrations (0001_initial_schema)
├── database/
│   ├── schema.sql            # Schema nghiệp vụ, Hybrid RAG (tsvector/HNSW), quyền bizpulse_readonly
│   └── seed_data.py          # Sinh 10.000 bản ghi tiếng Việt mô phỏng
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py           # FastAPI entrypoint (CORS, static, routers)
│       ├── api/              # schemas.py & routes/ (auth, chat, glossary, logs, feedback, health)
│       ├── services/         # Tầng nghiệp vụ
│       ├── repositories/     # Tầng truy vấn SQL
│       ├── core/             # config.py, db.py, llm.py, state_store.py
│       ├── rag/              # embedder.py, indexer.py, retriever.py (SQL CTE RRF)
│       ├── security/         # auth.py, sql_guard.py, pii_masker.py, rate_limit.py
│       └── agents/           # LangGraph workflow (state, prompts, trace, nodes, workflow, graph)
├── frontend/
│   ├── index.html            # Giao diện Light/Dark (Tailwind + Lucide + Chart.js)
│   ├── styles.css
│   └── js/                   # 9 ES Modules sạch (config, utils, charts, theme, pipeline, auth, chat, modals, main)
├── eval/                     # Bộ dữ liệu kiểm chuẩn Text-to-SQL
├── scripts/                  # test_e2e_live.py, run_eval_50.py
└── tests/                    # Bộ Unit Test pytest
```
