import json

from sqlalchemy import text

from backend.app.core.config import PROJECT_ROOT
from backend.app.core.db import rw_engine
from backend.app.rag.embedder import embed_text, to_pgvector_str
from backend.app.security.sql_guard import validate_and_sanitize_sql

TABLE_DESCRIPTIONS = {
    "customers": (
        "Khách hàng bán lẻ/TMĐT (chứa PII: full_name, email, phone). "
        "Enum segment: 'VIP', 'Regular', 'New'. "
        "Các thành phố: 'Hà Nội', 'TP. Hồ Chí Minh', 'Đà Nẵng', 'Hải Phòng', 'Cần Thơ', 'Bình Dương', 'Đồng Nai'."
    ),
    "products": (
        "Danh mục sản phẩm kinh doanh, giá vốn (cost_price) và giá bán niêm yết (unit_price), "
        "trạng thái hoạt động (is_active). Dùng tính lợi nhuận gộp và tỷ suất lợi nhuận."
    ),
    "inventory": (
        "Tồn kho hiện tại theo kho (warehouse_location: 'Kho Hà Nội', 'Kho TP.HCM', 'Kho Đà Nẵng'), "
        "số lượng tồn (stock_quantity) và ngưỡng đặt hàng lại (reorder_point). "
        "Sản phẩm sắp hết hàng khi stock_quantity <= reorder_point."
    ),
    "orders": (
        "Đơn hàng bán lẻ & TMĐT. Dữ liệu ngày order_date trong năm 2026 đến 2026-11-21. "
        "Enum channel: 'Shopee', 'TikTok Shop', 'Lazada', 'POS Cửa hàng', 'Website'. "
        "Enum status: 'completed', 'processing', 'cancelled', 'returned'. "
        "Doanh thu thuần tính trên status = 'completed'."
    ),
    "order_items": (
        "Chi tiết từng sản phẩm trong đơn hàng (quantity, unit_price, discount_rate, subtotal). "
        "Liên kết orders(order_id) và products(product_id)."
    ),
}

TARGET_TABLES = ("customers", "products", "inventory", "orders", "order_items")


def ensure_rag_search_indexes(conn) -> None:
    """Idempotently ensure content_tsv generated column, GIN index, and HNSW index exist."""
    conn.execute(
        text(
            """
            ALTER TABLE rag_documents
            ADD COLUMN IF NOT EXISTS content_tsv tsvector
            GENERATED ALWAYS AS (
                to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(content, ''))
            ) STORED;
            """
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_rag_documents_tsv "
            "ON rag_documents USING GIN (content_tsv);"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_rag_documents_embedding_hnsw "
            "ON rag_documents USING hnsw (embedding vector_cosine_ops);"
        )
    )


def index_all_documents() -> int:
    insert_sql = text(
        """
        INSERT INTO rag_documents (doc_type, title, content, metadata, embedding)
        VALUES (:doc_type, :title, :content, CAST(:metadata AS jsonb), CAST(:embedding AS vector))
        """
    )

    total_inserted = 0
    with rw_engine.begin() as conn:
        ensure_rag_search_indexes(conn)
        conn.execute(text("TRUNCATE TABLE rag_documents RESTART IDENTITY;"))

        # 1. 5 schema docs
        for tbl in TARGET_TABLES:
            cols_res = conn.execute(
                text(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = :tbl
                    ORDER BY ordinal_position
                    """
                ),
                {"tbl": tbl},
            ).fetchall()
            cols_str = ", ".join(f"{c[0]} ({c[1]})" for c in cols_res)
            content = (
                f"Bảng {tbl}: {TABLE_DESCRIPTIONS[tbl]}\n"
                f"Các cột: {cols_str}"
            )
            vec_str = to_pgvector_str(embed_text(content))
            conn.execute(
                insert_sql,
                {
                    "doc_type": "schema",
                    "title": f"Schema: {tbl}",
                    "content": content,
                    "metadata": json.dumps({"table": tbl}, ensure_ascii=False),
                    "embedding": vec_str,
                },
            )
            total_inserted += 1

        # 2. 5 glossary docs
        glossary_rows = conn.execute(
            text("SELECT term, definition, sql_formula FROM business_glossary ORDER BY glossary_id")
        ).fetchall()
        for term, definition, sql_formula in glossary_rows:
            content = f"Chỉ số: {term}\nĐịnh nghĩa: {definition}\nCông thức SQL: {sql_formula}"
            vec_str = to_pgvector_str(embed_text(content))
            conn.execute(
                insert_sql,
                {
                    "doc_type": "glossary",
                    "title": f"KPI: {term}",
                    "content": content,
                    "metadata": json.dumps({"term": term}, ensure_ascii=False),
                    "embedding": vec_str,
                },
            )
            total_inserted += 1

        # 3. 15 few_shot docs (ONLY few_shot_15.json — NEVER dev_val_set_15 or eval_set_50)
        few_shot_path = PROJECT_ROOT / "eval" / "few_shot_15.json"
        with open(few_shot_path, "r", encoding="utf-8") as f:
            few_shots = json.load(f)

        for item in few_shots:
            content = f"Câu hỏi: {item['question']}\nSQL chuẩn: {item['gold_sql']}"
            vec_str = to_pgvector_str(embed_text(item["question"] + "\n" + content))
            conn.execute(
                insert_sql,
                {
                    "doc_type": "few_shot",
                    "title": f"{item['id']}: {item['question'][:80]}",
                    "content": content,
                    "metadata": json.dumps(
                        {
                            "id": item["id"],
                            "difficulty": item["difficulty"],
                            "contains_pii": item["contains_pii"],
                        },
                        ensure_ascii=False,
                    ),
                    "embedding": vec_str,
                },
            )
            total_inserted += 1

        # 4. Promoted few-shot examples from Admin-approved query_feedback
        has_feedback_table = conn.execute(
            text("SELECT to_regclass('public.query_feedback')")
        ).scalar()
        if has_feedback_table:
            promoted_rows = conn.execute(
                text(
                    """
                    SELECT feedback_id, question, sql_text, user_email
                    FROM query_feedback
                    WHERE promoted_to_rag = TRUE
                    ORDER BY feedback_id
                    """
                )
            ).fetchall()
            for fb_id, question, sql_text, user_email in promoted_rows:
                is_safe, sanitized_sql, _ = validate_and_sanitize_sql(sql_text or "")
                if not is_safe:
                    continue
                q_clean = (question or "").strip()
                content = f"Câu hỏi: {q_clean}\nSQL chuẩn: {sanitized_sql}"
                vec_str = to_pgvector_str(embed_text(q_clean + "\n" + content))
                conn.execute(
                    insert_sql,
                    {
                        "doc_type": "few_shot",
                        "title": f"feedback-{fb_id}: {q_clean[:80]}",
                        "content": content,
                        "metadata": json.dumps(
                            {
                                "source": "user_feedback",
                                "feedback_id": fb_id,
                                "promoted_by": user_email or "",
                            },
                            ensure_ascii=False,
                        ),
                        "embedding": vec_str,
                    },
                )
                total_inserted += 1

    return total_inserted


if __name__ == "__main__":
    count = index_all_documents()
    print(f"Indexed {count} documents into rag_documents.")
