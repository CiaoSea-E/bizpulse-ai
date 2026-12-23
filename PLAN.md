# PLAN: BizPulse-AI — Production Architecture Refactoring (v2.0)

> **Mục tiêu:** Giải quyết triệt để 8 điểm yếu kiến trúc & độ sạch mã nguồn để đưa hệ thống từ mức MVP (7.5/10) lên chuẩn Production (8.5–9.0/10).
> **Nguyên tắc sống còn:** Thực hiện tuần tự từng pha (Pha 1 → Pha 7). Kết thúc mỗi pha **BẮT BUỘC** chạy `pytest -v` và `python scripts/test_e2e_live.py` đạt **100% PASS** mới được sang pha tiếp theo. Không phá vỡ hợp đồng API cũ (`/api/health`, `/api/auth/*`, `/api/chat`, `/api/approve`, `/api/logs`, `/api/glossary`, `/api/feedback`, `/api/session/{id}`).

---

## PHA 1: Stateless State Management (Loại bỏ RAM State `SESSION_MEMORY` & `PENDING_APPROVALS`)
**Mục tiêu:** Backend trở thành Stateless 100%, không mất phiên khi restart hoặc chạy nhiều worker.

1. **Thêm Redis vào `docker-compose.yml` & `config.py`:**
   - Thêm service `redis:7-alpine` vào `docker-compose.yml` (cổng `6379`).
   - Thêm biến `REDIS_URL` (mặc định rỗng), `SESSION_TTL_SECONDS=86400` (24h), `APPROVAL_TTL_SECONDS=900` (15 phút) vào `backend/app/core/config.py`.
2. **Tạo tầng trừu tượng `backend/app/core/state_store.py`:**
   - Giao diện thống nhất: `get_session(session_id)`, `append_session_turn(session_id, role, content)`, `delete_session(session_id)`, `save_approval(approval_id, payload)`, `get_approval(approval_id)`, `delete_approval(approval_id)`.
   - **Chiến lược kép tự động:** Nếu `REDIS_URL` được cấu hình và kết nối được → dùng Redis (`redis` Python client) với `SETEX` TTL. Nếu không có Redis (môi trường local/Render Free) → tự động fallback sang 2 bảng PostgreSQL `app_sessions` và `app_pending_approvals` (có cột `expires_at TIMESTAMPTZ` + dọn bản ghi hết hạn tự động).
   - Cập nhật `database/schema.sql` bổ sung 2 bảng `app_sessions` và `app_pending_approvals` (đảm bảo `bizpulse_readonly` bị `REVOKE ALL` trên 2 bảng này).
3. **Thay thế `SESSION_MEMORY` và `PENDING_APPROVALS` trong `backend/app/agents/graph.py`** bằng `state_store`.

**Nghiệm thu Pha 1:**
- Viết thêm unit test trong `tests/test_state_store.py` kiểm tra lưu/đọc/xóa/hết hạn TTL.
- Chạy `pytest -v` + `python scripts/test_e2e_live.py` đạt 100% PASS.

---

## PHA 2: Tách nhỏ `backend/app/agents/graph.py` (960 dòng → Gói module gọn)
**Mục tiêu:** Chia trách nhiệm rõ ràng, mỗi file 100–220 dòng, dễ bảo trì và test từng node.

1. Tách `backend/app/agents/graph.py` thành 5 module trong `backend/app/agents/`:
   - `state.py`: `AgentState` và các kiểu dữ liệu trung gian.
   - `prompts.py`: Toàn bộ system prompt, luật nghiệp vụ SQL (bổ sung ghi chú rõ đơn vị `discount_rate` đã lưu dạng %, và chỉ lọc `status = 'completed'` với chỉ số doanh thu/lợi nhuận trừ khi người dùng hỏi mọi trạng thái).
   - `trace.py`: `BASE_STEPS`, khởi tạo/cập nhật trace 8 bước, tính `total_ms`.
   - `nodes.py`: 5 node LangGraph (`classify_intent`, `retrieve_context`, `generate_sql`, `validate_and_explain`, `repair_sql`) + `analyze_results` và `_fallback_chart_config`.
   - `workflow.py`: Xây dựng `StateGraph`, `run_phase_a`, `run_phase_b`, `clear_session`.
2. Giữ `backend/app/agents/graph.py` làm file facade ngắn (< 25 dòng) re-export `run_phase_a`, `run_phase_b`, `clear_session` để không làm gãy bất kỳ import nào ở `scripts/run_eval_50.py` hay `tests/`.

**Nghiệm thu Pha 2:**
- Không file nào trong `backend/app/agents/` vượt quá 300 dòng.
- Chạy `pytest -v` + `python scripts/test_e2e_live.py` đạt 100% PASS.

---

## PHA 3: Tái cấu trúc Backend theo 3-Layer Architecture (`routes` / `services` / `repositories`)
**Mục tiêu:** Tách biệt hoàn toàn giao thức HTTP, logic nghiệp vụ và câu truy vấn SQL.

1. **Tạo `backend/app/api/schemas.py`:** Gom toàn bộ Pydantic request/response models.
2. **Tạo `backend/app/repositories/`:**
   - `auth_repo.py`: Truy vấn bảng `users`.
   - `glossary_repo.py`: Đọc/thêm bảng `business_glossary`.
   - `log_repo.py`: Ghi/đọc bảng `query_logs`.
   - `feedback_repo.py`: Ghi bảng `query_feedback` và promote mẫu vào `rag_documents`.
3. **Tạo `backend/app/services/`:**
   - `auth_service.py`, `glossary_service.py`, `log_service.py`, `feedback_service.py`, `health_service.py`.
4. **Tạo `backend/app/api/routes/`:**
   - `auth.py`, `chat.py`, `glossary.py`, `logs.py`, `feedback.py`, `health.py`.
5. **Thu gọn `backend/app/main.py` (< 100 dòng):** Chỉ khởi tạo FastAPI app, gắn middleware, mount `/static` và `include_router(...)`.

**Nghiệm thu Pha 3:**
- `backend/app/main.py` không còn bất kỳ câu SQL `text(...)` nào.
- Chạy `pytest -v` + `python scripts/test_e2e_live.py` đạt 100% PASS.

---

## PHA 4: Nâng cấp Hybrid RAG (Semantic Embedding thật + PostgreSQL `tsvector` + HNSW + SQL RRF)
**Mục tiêu:** Hiểu từ đồng nghĩa tiếng Việt và loại bỏ việc kéo toàn bộ `few_shot` lên RAM Python.

1. **Nâng cấp `backend/app/rag/embedder.py`:**
   - Nếu có `GEMINI_API_KEY` hợp lệ: gọi Gemini `text-embedding-004` (768 chiều) qua SDK `google-genai` kèm `@lru_cache(maxsize=512)` để tránh gọi lặp cùng 1 truy vấn.
   - Nếu thiếu key hoặc API lỗi/hết quota: tự động fallback sang Deterministic 768-dim Feature Hashing kèm log cảnh báo rõ ràng (không làm sập hệ thống).
2. **Nâng cấp `database/schema.sql` & `backend/app/rag/indexer.py`:**
   - Bổ sung cột `content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(content, ''))) STORED` và chỉ mục `GIN` trên `rag_documents`.
   - Tạo chỉ mục `HNSW` (`vector_cosine_ops`) trên cột `embedding` của `rag_documents`.
   - Cập nhật chú thích trong `schema.sql` khớp 100% với cơ chế thực tế.
3. **Tối ưu `backend/app/rag/retriever.py`:**
   - Thay vòng lặp tính từ khóa bằng Python trên RAM bằng **1 câu SQL CTE duy nhất** kết hợp xếp hạng vector (`embedding <=> :q_emb`) và xếp hạng Full-Text Search (`ts_rank_cd(content_tsv, plainto_tsquery('simple', :q))`) theo công thức **RRF (`1/(60 + rank)`)** ngay trong PostgreSQL.
4. Chạy lại `python -m backend.app.rag.indexer` để cập nhật vector & `content_tsv` cho toàn bộ tài liệu RAG.

**Nghiệm thu Pha 4:**
- Kiểm tra câu SQL trong `retriever.py` không còn tải toàn bộ `all_fs_rows` lên RAM.
- Chạy `pytest -v` + `python scripts/test_e2e_live.py` đạt 100% PASS.

---

## PHA 5: Async I/O & Real-Time SSE Streaming cho 8 bước LangGraph
**Mục tiêu:** Tăng khả năng chịu tải đồng thời và hiển thị tiến độ 8 bước thật thay vì animation giả 450ms.

1. **Backend (`backend/app/api/routes/chat.py` & `backend/app/agents/workflow.py`):**
   - Chuyển các endpoint nặng (`/api/chat`, `/api/approve`) sang `async def` sử dụng `asyncio.to_thread(...)` để không chặn event loop của Uvicorn.
   - Bổ sung endpoint `POST /api/chat/stream` trả về `StreamingResponse(..., media_type="text/event-stream")` phát sự kiện `event: step` sau mỗi node LangGraph hoàn thành và `event: result` khi kết thúc Phase A.
   - Giữ nguyên `POST /api/chat` hoạt động bình thường để tương thích 100% với `test_e2e_live.py`.
2. **Frontend:**
   - Khi gửi câu hỏi, đọc luồng SSE từ `POST /api/chat/stream` (qua `fetch` + `ReadableStream`) để cập nhật trực tiếp từng bước trên bảng `Luồng xử lý thực tế` theo thời gian thực (bỏ `setInterval` 450ms giả lập ở Phase A).

**Nghiệm thu Pha 5:**
- Mở trình duyệt kiểm tra từng bước 1 → 6 sáng lên theo đúng tiến độ backend trả về.
- Chạy `pytest -v` + `python scripts/test_e2e_live.py` đạt 100% PASS.

---

## PHA 6: Tách `frontend/app.js` (1.473 dòng) sang ES Modules sạch
**Mục tiêu:** Code giao diện dễ đọc, tách biệt trách nhiệm, không cần bước build phức tạp.

1. Tách `frontend/app.js` thành các ES Module trong `frontend/js/`:
   - `config.js`: Hằng số, `FRIENDLY_COLUMN_MAP`, `BASE_PIPELINE_STEPS`.
   - `utils.js`: `escapeHtml`, format số/tiền/bytes/trục, `formatSqlPretty`, `refreshIcons`, `downloadCsv`, `copyText`.
   - `theme.js`: Quản lý Light Minimalist / Studio Dark, cập nhật icon và biểu đồ.
   - `auth.js`: `authFetch`, đăng nhập/đăng xuất, modal login, hiển thị sidebar user.
   - `pipeline.js`: Bảng theo dõi 8 bước LangGraph và bộ đọc SSE.
   - `charts.js`: Quản lý `chartInstances`, `renderChart`, `destroyAllCharts`.
   - `chat.js`: Render tin nhắn, HITL card, Result card, KPI cards, follow-ups, feedback.
   - `modals.js`: Modal Từ điển chỉ số & Modal Lịch sử truy vấn.
   - `main.js`: Điểm vào duy nhất, gắn event listeners và khởi tạo ứng dụng.
2. Cập nhật `frontend/index.html` dùng `<script type="module" src="/static/js/main.js"></script>` và xóa tệp `frontend/app.js` cũ sau khi xác nhận mọi chức năng chạy mượt.

**Nghiệm thu Pha 6:**
- Kiểm tra trình duyệt ở `http://localhost:8000`: Đăng nhập Analyst/Admin, đổi Sáng/Tối, gửi câu hỏi SSE, Duyệt HITL, xem biểu đồ, tải CSV, mở 2 Modal, bấm `Phiên mới` → 0 lỗi Console, 0 lỗi 404.

---

## PHA 7: Production Security, Rate Limiting, Alembic Migrations & CI/CD
**Mục tiêu:** Đạt chuẩn vận hành doanh nghiệp và tự động kiểm soát chất lượng mã nguồn.

1. **Khóa chặt CORS (`backend/app/core/config.py`, `backend/app/main.py`):**
   - Thêm `CORS_ORIGINS` (mặc định `http://localhost:8000,http://127.0.0.1:8000`), tuyệt đối không dùng `allow_origins=["*"]` đi cùng `allow_credentials=True`.
2. **Rate Limiting (`backend/app/security/rate_limit.py`):**
   - Áp dụng giới hạn tần suất request theo IP/User (ví dụ: `/api/auth/login` tối đa 10 lần/phút, `/api/chat` tối đa 20 lần/phút) trả về HTTP `429 Too Many Requests` khi vượt ngưỡng.
3. **Database Migrations với Alembic:**
   - Khởi tạo thư mục `alembic/` và `alembic.ini`, tạo bản migration gốc đồng bộ với `database/schema.sql` (bao gồm `app_sessions`, `app_pending_approvals`, `content_tsv`, `HNSW` index).
4. **Code Quality & GitHub Actions CI:**
   - Tạo `pyproject.toml` cấu hình `ruff` (lint + format) và `pytest`.
   - Cập nhật `backend/requirements.txt` đầy đủ các gói mới (`redis`, `alembic`, `ruff`).
   - Tạo `.github/workflows/ci.yml` tự động chạy `ruff check .` và `pytest -v` khi push/PR.

**Nghiệm thu cuối cùng (Toàn hệ thống v2.0):**
- `ruff check backend tests scripts` → 0 lỗi.
- `pytest -v` → 100% PASS (đầy đủ unit test bảo mật + state store + rate limit).
- `python scripts/test_e2e_live.py` → 9/9 PASS.
- (Tùy chọn sau cùng) Chạy lại `python scripts/run_eval_50.py --delay 2.0` để đo mức cải thiện Execution Accuracy sau khi nâng cấp Semantic Embedding & prompt.
