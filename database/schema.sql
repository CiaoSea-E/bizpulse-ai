-- Kích hoạt tiện ích pgvector cho tìm kiếm ngữ nghĩa
CREATE EXTENSION IF NOT EXISTS vector;

-- Xóa bảng cũ theo thứ tự phụ thuộc nếu chạy lại từ đầu
DROP TABLE IF EXISTS query_feedback, query_logs, users, rag_documents, business_glossary, inventory, order_items, orders, products, customers CASCADE;

-- 1. Bảng Khách hàng (chứa các cột PII: full_name, email, phone cần che với Analyst)
CREATE TABLE customers (
    customer_id     SERIAL PRIMARY KEY,
    full_name       VARCHAR(120) NOT NULL,
    email           VARCHAR(150) UNIQUE NOT NULL,
    phone           VARCHAR(20) NOT NULL,
    segment         VARCHAR(20) NOT NULL CHECK (segment IN ('VIP', 'Regular', 'New')),
    city            VARCHAR(80) NOT NULL,
    created_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 2. Bảng Sản phẩm
CREATE TABLE products (
    product_id      SERIAL PRIMARY KEY,
    sku             VARCHAR(40) UNIQUE NOT NULL,
    product_name    VARCHAR(200) NOT NULL,
    category        VARCHAR(80) NOT NULL,
    cost_price      NUMERIC(15, 2) NOT NULL CHECK (cost_price >= 0),
    unit_price      NUMERIC(15, 2) NOT NULL CHECK (unit_price >= 0),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 3. Bảng Đơn hàng
CREATE TABLE orders (
    order_id        SERIAL PRIMARY KEY,
    order_code      VARCHAR(40) UNIQUE NOT NULL,
    customer_id     INT NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
    order_date      TIMESTAMP NOT NULL,
    channel         VARCHAR(40) NOT NULL CHECK (channel IN ('Shopee', 'TikTok Shop', 'Lazada', 'POS Cửa hàng', 'Website')),
    status          VARCHAR(20) NOT NULL CHECK (status IN ('completed', 'processing', 'cancelled', 'returned')),
    discount_amount NUMERIC(15, 2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
    total_amount    NUMERIC(15, 2) NOT NULL CHECK (total_amount >= 0)
);

-- 4. Bảng Chi tiết đơn hàng
CREATE TABLE order_items (
    order_item_id   SERIAL PRIMARY KEY,
    order_id        INT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id      INT NOT NULL REFERENCES products(product_id) ON DELETE RESTRICT,
    quantity        INT NOT NULL CHECK (quantity > 0),
    unit_price      NUMERIC(15, 2) NOT NULL CHECK (unit_price >= 0),
    discount_rate   NUMERIC(5, 2) NOT NULL DEFAULT 0 CHECK (discount_rate >= 0 AND discount_rate <= 100),
    subtotal        NUMERIC(15, 2) NOT NULL CHECK (subtotal >= 0)
);

-- 5. Bảng Tồn kho
CREATE TABLE inventory (
    inventory_id        SERIAL PRIMARY KEY,
    product_id          INT UNIQUE NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    warehouse_location  VARCHAR(80) NOT NULL,
    stock_quantity      INT NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0),
    reorder_point       INT NOT NULL DEFAULT 20 CHECK (reorder_point >= 0),
    last_restocked_at   TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Bảng Từ điển thuật ngữ chỉ số nghiệp vụ SME (Admin quản lý - UC-06)
CREATE TABLE business_glossary (
    glossary_id     SERIAL PRIMARY KEY,
    term            VARCHAR(120) UNIQUE NOT NULL,
    definition      TEXT NOT NULL,
    sql_formula     TEXT NOT NULL,
    updated_by      VARCHAR(80) DEFAULT 'admin',
    updated_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Bảng lưu trữ Vector Embedding & Full-Text Search (tsvector) cho Hybrid RAG
-- embedding: vector(768) từ Gemini gemini-embedding-001 (fallback deterministic feature hashing khi thiếu key)
CREATE TABLE rag_documents (
    doc_id          SERIAL PRIMARY KEY,
    doc_type        VARCHAR(30) NOT NULL CHECK (doc_type IN ('schema', 'glossary', 'few_shot')),
    title           VARCHAR(150) NOT NULL,
    content         TEXT NOT NULL,
    metadata        JSONB DEFAULT '{}'::jsonb,
    embedding       vector(768),
    content_tsv     tsvector GENERATED ALWAYS AS (
                        to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(content, ''))
                    ) STORED
);

-- Đánh chỉ mục tối ưu tốc độ truy vấn & EXPLAIN Index Scan
CREATE INDEX idx_orders_order_date ON orders(order_date);
CREATE INDEX idx_orders_customer_id ON orders(customer_id);
CREATE INDEX idx_orders_status ON orders(status);
CREATE INDEX idx_order_items_order_id ON order_items(order_id);
CREATE INDEX idx_order_items_product_id ON order_items(product_id);
CREATE INDEX idx_inventory_stock_qty ON inventory(stock_quantity);
CREATE INDEX idx_rag_documents_type ON rag_documents(doc_type);
CREATE INDEX idx_rag_documents_tsv ON rag_documents USING GIN (content_tsv);
CREATE INDEX idx_rag_documents_embedding_hnsw ON rag_documents USING hnsw (embedding vector_cosine_ops);


-- 6. Tạo role chỉ đọc an toàn (Read-Only) phục vụ phân quyền và tuân thủ PLO 6
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bizpulse_readonly') THEN
        CREATE ROLE bizpulse_readonly WITH LOGIN PASSWORD 'readonly_password_2026';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE bizpulse_db TO bizpulse_readonly;
GRANT USAGE ON SCHEMA public TO bizpulse_readonly;
GRANT SELECT ON customers, products, orders, order_items, inventory, business_glossary, rag_documents TO bizpulse_readonly;
-- Bảng mới mặc định KHÔNG đọc được; quyền của Analyst nằm trong database/analyst_access.sql
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM bizpulse_readonly;

-- 7. Bảng hệ thống: Người dùng (2 vai trò), Audit Log truy vấn, và Phản hồi RAG
CREATE TABLE IF NOT EXISTS users (
    user_id         SERIAL PRIMARY KEY,
    email           VARCHAR(120) UNIQUE NOT NULL,
    full_name       VARCHAR(120),
    password_hash   TEXT NOT NULL,
    role            VARCHAR(20) NOT NULL CHECK (role IN ('analyst', 'admin')),
    created_at      TIMESTAMP DEFAULT NOW()
);

-- Chặn tuyệt đối bizpulse_readonly truy vấn bảng users
REVOKE ALL ON TABLE users FROM bizpulse_readonly;

CREATE TABLE IF NOT EXISTS query_logs (
    log_id          SERIAL PRIMARY KEY,
    user_email      VARCHAR(120),
    role            VARCHAR(20),
    session_id      VARCHAR(64),
    question        TEXT NOT NULL,
    generated_sql   TEXT,
    status          VARCHAR(30),
    estimated_rows  INT DEFAULT 0,
    estimated_bytes INT DEFAULT 0,
    row_count       INT DEFAULT 0,
    duration_ms     INT DEFAULT 0,
    pii_masked      BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMP DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_query_logs_user_email ON query_logs(user_email);
CREATE INDEX IF NOT EXISTS idx_query_logs_created_at ON query_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS query_feedback (
    feedback_id     SERIAL PRIMARY KEY,
    log_id          INT REFERENCES query_logs(log_id) ON DELETE SET NULL,
    user_email      VARCHAR(120),
    question        TEXT NOT NULL,
    sql_text        TEXT NOT NULL,
    rating          SMALLINT CHECK (rating IN (-1, 1)),
    promoted_to_rag BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMP DEFAULT NOW()
);

-- 8. Bảng lưu trạng thái Stateless (fallback khi không cấu hình Redis)
CREATE TABLE IF NOT EXISTS app_sessions (
    session_id      VARCHAR(128) PRIMARY KEY,
    messages        JSONB NOT NULL DEFAULT '[]'::jsonb,
    expires_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_app_sessions_expires_at ON app_sessions(expires_at);

CREATE TABLE IF NOT EXISTS app_pending_approvals (
    approval_id     VARCHAR(128) PRIMARY KEY,
    payload         JSONB NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_app_pending_approvals_expires_at ON app_pending_approvals(expires_at);

-- Chặn tuyệt đối bizpulse_readonly truy vấn log và các bảng trạng thái nội bộ
REVOKE ALL ON TABLE query_logs, query_feedback, app_sessions, app_pending_approvals FROM bizpulse_readonly;
