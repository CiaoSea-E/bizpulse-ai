"""Initial BizPulse-AI v2.0 schema (business tables, Hybrid RAG tsvector/HNSW, system & state tables).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-23
"""

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS customers (
            customer_id     SERIAL PRIMARY KEY,
            full_name       VARCHAR(120) NOT NULL,
            email           VARCHAR(150) UNIQUE NOT NULL,
            phone           VARCHAR(20) NOT NULL,
            segment         VARCHAR(20) NOT NULL CHECK (segment IN ('VIP', 'Regular', 'New')),
            city            VARCHAR(80) NOT NULL,
            created_at      TIMESTAMP NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS products (
            product_id      SERIAL PRIMARY KEY,
            sku             VARCHAR(40) UNIQUE NOT NULL,
            product_name    VARCHAR(200) NOT NULL,
            category        VARCHAR(80) NOT NULL,
            cost_price      NUMERIC(15, 2) NOT NULL CHECK (cost_price >= 0),
            unit_price      NUMERIC(15, 2) NOT NULL CHECK (unit_price >= 0),
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            created_at      TIMESTAMP NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS orders (
            order_id        SERIAL PRIMARY KEY,
            order_code      VARCHAR(40) UNIQUE NOT NULL,
            customer_id     INT NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
            order_date      TIMESTAMP NOT NULL,
            channel         VARCHAR(40) NOT NULL CHECK (channel IN ('Shopee', 'TikTok Shop', 'Lazada', 'POS Cửa hàng', 'Website')),
            status          VARCHAR(20) NOT NULL CHECK (status IN ('completed', 'processing', 'cancelled', 'returned')),
            discount_amount NUMERIC(15, 2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
            total_amount    NUMERIC(15, 2) NOT NULL CHECK (total_amount >= 0)
        );
        CREATE TABLE IF NOT EXISTS order_items (
            order_item_id   SERIAL PRIMARY KEY,
            order_id        INT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
            product_id      INT NOT NULL REFERENCES products(product_id) ON DELETE RESTRICT,
            quantity        INT NOT NULL CHECK (quantity > 0),
            unit_price      NUMERIC(15, 2) NOT NULL CHECK (unit_price >= 0),
            discount_rate   NUMERIC(5, 2) NOT NULL DEFAULT 0 CHECK (discount_rate >= 0 AND discount_rate <= 100),
            subtotal        NUMERIC(15, 2) NOT NULL CHECK (subtotal >= 0)
        );
        CREATE TABLE IF NOT EXISTS inventory (
            inventory_id        SERIAL PRIMARY KEY,
            product_id          INT UNIQUE NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
            warehouse_location  VARCHAR(80) NOT NULL,
            stock_quantity      INT NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0),
            reorder_point       INT NOT NULL DEFAULT 20 CHECK (reorder_point >= 0),
            last_restocked_at   TIMESTAMP NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMP NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS business_glossary (
            glossary_id     SERIAL PRIMARY KEY,
            term            VARCHAR(120) UNIQUE NOT NULL,
            definition      TEXT NOT NULL,
            sql_formula     TEXT NOT NULL,
            updated_by      VARCHAR(80) DEFAULT 'admin',
            updated_at      TIMESTAMP NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS rag_documents (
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
        CREATE INDEX IF NOT EXISTS idx_orders_order_date ON orders(order_date);
        CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders(customer_id);
        CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
        CREATE INDEX IF NOT EXISTS idx_order_items_order_id ON order_items(order_id);
        CREATE INDEX IF NOT EXISTS idx_order_items_product_id ON order_items(product_id);
        CREATE INDEX IF NOT EXISTS idx_inventory_stock_qty ON inventory(stock_quantity);
        CREATE INDEX IF NOT EXISTS idx_rag_documents_type ON rag_documents(doc_type);
        CREATE INDEX IF NOT EXISTS idx_rag_documents_tsv ON rag_documents USING GIN (content_tsv);
        CREATE INDEX IF NOT EXISTS idx_rag_documents_embedding_hnsw ON rag_documents USING hnsw (embedding vector_cosine_ops);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id         SERIAL PRIMARY KEY,
            email           VARCHAR(120) UNIQUE NOT NULL,
            full_name       VARCHAR(120),
            password_hash   TEXT NOT NULL,
            role            VARCHAR(20) NOT NULL CHECK (role IN ('analyst', 'admin')),
            created_at      TIMESTAMP DEFAULT NOW()
        );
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
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bizpulse_readonly') THEN
                REVOKE ALL ON TABLE users, app_sessions, app_pending_approvals FROM bizpulse_readonly;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS
            app_pending_approvals,
            app_sessions,
            query_feedback,
            query_logs,
            users,
            rag_documents,
            business_glossary,
            inventory,
            order_items,
            orders,
            products,
            customers
        CASCADE;
        """
    )
