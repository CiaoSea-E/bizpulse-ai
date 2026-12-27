# Hướng dẫn Deploy Online BizPulse-AI (Neon / Supabase + Render)

## 1. Chuẩn bị PostgreSQL Cloud (Neon hoặc Supabase)
1. Tạo project PostgreSQL mới hỗ trợ tiện ích `pgvector`.
2. Kết nối vào database vừa tạo và chạy file `database/schema.sql` để khởi tạo bảng, chỉ mục, và role chỉ đọc `bizpulse_readonly`.
3. Nạp dữ liệu mẫu 10.000 dòng và lập chỉ mục Hybrid RAG từ máy local (trỏ `DATABASE_URL` về DB Cloud):
   ```bash
   python database/seed_data.py
   python -m backend.app.rag.indexer
   ```
   > **Lưu ý:** Khi khởi động ứng dụng lần đầu, `init_system_tables()` tự động tạo `users`, `query_logs`, `query_feedback`, áp dụng `database/analyst_access.sql` (role Analyst và view che PII) và seed 2 tài khoản demo (`analyst@bizpulse.vn` / `analyst123` và `admin@bizpulse.vn` / `admin123`).

## 2. Cấu hình biến môi trường trên Render
Render đọc cấu hình sẵn từ `render.yaml` (`uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`). Bạn cần khai báo các biến sau trên Render Dashboard:

| Biến môi trường | Mô tả |
|---|---|
| `DATABASE_URL` | Chuỗi kết nối PostgreSQL Read-Write (admin/migrations/logs/auth) |
| `READ_ONLY_DATABASE_URL` | Chuỗi kết nối PostgreSQL Read-Only sử dụng role `bizpulse_readonly` |
| `GROQ_API_KEY` | API key của Groq Cloud |
| `GROQ_MODEL` | Model ưu tiên (ví dụ `llama-3.3-70b-versatile` hoặc `openai/gpt-oss-120b`) |
| `GEMINI_API_KEY` | (Tùy chọn) API key dự phòng cho Gemini |
| `JWT_SECRET` | Chuỗi bí mật ký JWT HS256 (Render tự sinh nếu dùng `render.yaml`) |
| `SEED_DEMO_ACCOUNTS` | Đặt `false` nếu dùng dữ liệu thật: 2 tài khoản demo có mật khẩu công khai |
| `TRUSTED_PROXY_HOPS` | Số lớp proxy phía trước app. Mặc định `0`: mọi người dùng sau cùng một proxy chung giới hạn đăng nhập theo IP. Chỉ tăng khi đã kiểm tra header `X-Forwarded-For` thực tế |

> `DATABASE_URL` phải dùng tài khoản có quyền `CREATEROLE` và sở hữu các bảng, vì app tạo role `bizpulse_analyst` khi khởi động.

## 3. Kiểm tra sau khi Deploy
- Truy cập `https://<ten-app>.onrender.com/api/health` xác nhận `status: "ok"`, `db_connected: true`, `retail_rows: 10000`.
- Mở trang chủ `https://<ten-app>.onrender.com` và đăng nhập bằng 1 trong 2 tài khoản demo.
