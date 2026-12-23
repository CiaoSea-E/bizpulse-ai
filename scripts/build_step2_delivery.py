import json
import os
import shutil
import sys
from pathlib import Path

import pandas as pd
import psycopg2
from dotenv import load_dotenv
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# Ensure UTF-8 stdout on Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/bizpulse_db",
)
READ_ONLY_DATABASE_URL = os.getenv(
    "READ_ONLY_DATABASE_URL",
    "postgresql://bizpulse_readonly:readonly_password_2026@localhost:5432/bizpulse_db",
)

EVAL_DIR = BASE_DIR / "eval"
DELIVERY_DIR = BASE_DIR / "data_delivery"
CSV_DIR = DELIVERY_DIR / "csv"
LABELED_JSON_DIR = DELIVERY_DIR / "labeled_json"

DATASET_FILES = [
    ("Few_Shot_15", EVAL_DIR / "few_shot_15.json"),
    ("Dev_Val_15", EVAL_DIR / "dev_val_set_15.json"),
    ("Test_50", EVAL_DIR / "eval_set_50.json"),
]

TABLES = [
    "customers",
    "products",
    "inventory",
    "orders",
    "order_items",
    "business_glossary",
]


def audit_database(conn) -> dict:
    cur = conn.cursor()
    print("=== 1. DATABASE QUALITY AUDIT ===")

    expected_counts = {
        "customers": 1000,
        "products": 200,
        "inventory": 200,
        "orders": 3000,
        "order_items": 5600,
        "business_glossary": 5,
    }

    counts = {}
    for tbl, exp_cnt in expected_counts.items():
        cur.execute(f"SELECT COUNT(*) FROM {tbl};")
        cnt = cur.fetchone()[0]
        counts[tbl] = cnt
        status = "PASS" if cnt == exp_cnt else f"FAIL (expected {exp_cnt})"
        print(f"  - {tbl:<18}: {cnt:>6,} rows [{status}]")
        assert cnt == exp_cnt, f"Row count mismatch on {tbl}: {cnt} != {exp_cnt}"

    business_total = sum(counts[t] for t in ["customers", "products", "inventory", "orders", "order_items"])
    print(f"  => Total 5 business tables: {business_total:,} rows")
    assert business_total == 10000, f"Expected 10,000 rows, got {business_total}"

    integrity_checks = {
        "null_customers": "SELECT COUNT(*) FROM customers WHERE full_name IS NULL OR email IS NULL OR phone IS NULL OR segment IS NULL OR city IS NULL;",
        "null_products": "SELECT COUNT(*) FROM products WHERE sku IS NULL OR product_name IS NULL OR category IS NULL OR cost_price IS NULL OR unit_price IS NULL;",
        "null_orders": "SELECT COUNT(*) FROM orders WHERE order_code IS NULL OR customer_id IS NULL OR order_date IS NULL OR channel IS NULL OR status IS NULL OR total_amount IS NULL;",
        "null_order_items": "SELECT COUNT(*) FROM order_items WHERE order_id IS NULL OR product_id IS NULL OR quantity IS NULL OR unit_price IS NULL OR subtotal IS NULL;",
        "negative_prices_or_qty": """
            SELECT (
                (SELECT COUNT(*) FROM products WHERE cost_price < 0 OR unit_price < 0) +
                (SELECT COUNT(*) FROM orders WHERE discount_amount < 0 OR total_amount < 0) +
                (SELECT COUNT(*) FROM order_items WHERE quantity <= 0 OR unit_price < 0 OR subtotal < 0) +
                (SELECT COUNT(*) FROM inventory WHERE stock_quantity < 0 OR reorder_point < 0)
            );
        """,
        "duplicate_emails": "SELECT COUNT(*) FROM (SELECT email FROM customers GROUP BY email HAVING COUNT(*) > 1) t;",
        "duplicate_phones": "SELECT COUNT(*) FROM (SELECT phone FROM customers GROUP BY phone HAVING COUNT(*) > 1) t;",
        "duplicate_skus": "SELECT COUNT(*) FROM (SELECT sku FROM products GROUP BY sku HAVING COUNT(*) > 1) t;",
        "duplicate_order_codes": "SELECT COUNT(*) FROM (SELECT order_code FROM orders GROUP BY order_code HAVING COUNT(*) > 1) t;",
        "arithmetic_mismatch": """
            SELECT COUNT(*) FROM orders o
            JOIN (
                SELECT order_id, ROUND(SUM(subtotal), 2) AS calc_total
                FROM order_items
                GROUP BY order_id
            ) oi ON o.order_id = oi.order_id
            WHERE ABS(o.total_amount - oi.calc_total) > 0.01;
        """,
    }

    integrity_results = {}
    for name, sql in integrity_checks.items():
        cur.execute(sql)
        val = cur.fetchone()[0]
        integrity_results[name] = val
        print(f"  - Check {name:<24}: {val} errors [{'PASS' if val == 0 else 'FAIL'}]")
        assert val == 0, f"Integrity check failed: {name} = {val}"

    # Sample 5 customers
    cur.execute("SELECT customer_id, full_name, email, phone, segment, city FROM customers ORDER BY customer_id LIMIT 5;")
    sample_customers = cur.fetchall()
    print("\n  Sample 5 customers:")
    for row in sample_customers:
        print(f"    {row}")

    # Distribution stats
    stats = {}
    cur.execute("SELECT segment, COUNT(*) FROM customers GROUP BY segment ORDER BY COUNT(*) DESC;")
    stats["segments"] = cur.fetchall()

    cur.execute("SELECT city, COUNT(*) FROM customers GROUP BY city ORDER BY COUNT(*) DESC;")
    stats["cities"] = cur.fetchall()

    cur.execute("SELECT channel, COUNT(*) FROM orders GROUP BY channel ORDER BY COUNT(*) DESC;")
    stats["channels"] = cur.fetchall()

    cur.execute("SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY COUNT(*) DESC;")
    stats["statuses"] = cur.fetchall()

    cur.execute("SELECT COUNT(*) FROM inventory WHERE stock_quantity <= reorder_point;")
    stats["low_stock_count"] = cur.fetchone()[0]

    cur.close()
    return {
        "counts": counts,
        "business_total": business_total,
        "integrity": integrity_results,
        "sample_customers": sample_customers,
        "stats": stats,
    }


def verify_datasets(ro_conn) -> dict:
    print("\n=== 2. TEXT-TO-SQL DATASETS & GOLD SQL EXECUTION ===")
    all_questions = {}
    all_sqls = {}
    summary_rows = []

    cur = ro_conn.cursor()
    total_valid_sql = 0
    total_passed_sql = 0
    failures = []

    for split_name, path in DATASET_FILES:
        with open(path, "r", encoding="utf-8") as f:
            items = json.load(f)

        print(f"\n  Split: {split_name} ({len(items)} items)")
        for item in items:
            q_id = item["id"]
            q_text = item["question"].strip()
            intent = item["intent_type"]
            diff = item["difficulty"]
            sql = item["gold_sql"].strip()
            pii = item["contains_pii"]

            assert set(item.keys()) == {"id", "question", "intent_type", "difficulty", "gold_sql", "contains_pii"}, (
                f"Invalid keys in {q_id}: {item.keys()}"
            )
            assert q_text not in all_questions, f"Duplicate question across datasets: {q_id} vs {all_questions[q_text]}"
            all_questions[q_text] = q_id

            if sql:
                assert sql not in all_sqls, f"Duplicate gold_sql across datasets: {q_id} vs {all_sqls[sql]}"
                all_sqls[sql] = q_id

            row_count = None
            if intent == "valid_sql":
                total_valid_sql += 1
                try:
                    cur.execute(sql)
                    rows = cur.fetchall()
                    row_count = len(rows)
                    if row_count == 0:
                        failures.append((q_id, "Returned 0 rows", sql))
                        print(f"    [WARN 0 ROWS] {q_id}: {sql}")
                    else:
                        total_passed_sql += 1
                except Exception as exc:
                    ro_conn.rollback()
                    failures.append((q_id, str(exc), sql))
                    print(f"    [SQL ERROR] {q_id}: {exc}")
            else:
                assert sql == "", f"Non-valid_sql item {q_id} must have empty gold_sql"

            summary_rows.append({
                "split": split_name,
                "id": q_id,
                "intent_type": intent,
                "difficulty": diff,
                "contains_pii": pii,
                "row_count": row_count,
            })

    cur.close()
    pass_rate = (total_passed_sql / total_valid_sql * 100) if total_valid_sql else 0.0
    print(f"\n  => Gold SQL Execution Pass Rate: {total_passed_sql}/{total_valid_sql} ({pass_rate:.2f}%)")
    if failures:
        raise RuntimeError(f"{len(failures)} gold_sql queries failed or returned 0 rows: {failures}")

    return {
        "total_items": len(summary_rows),
        "total_valid_sql": total_valid_sql,
        "total_passed_sql": total_passed_sql,
        "pass_rate": pass_rate,
        "summary_df": pd.DataFrame(summary_rows),
    }


def style_worksheet(ws, wrap_cols=None):
    wrap_cols = wrap_cols or set()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")

    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.freeze_panes = "A2"

    for col_idx, col_cells in enumerate(ws.columns, start=1):
        col_letter = get_column_letter(col_idx)
        header_val = str(ws.cell(row=1, column=col_idx).value or "")
        max_len = len(header_val)
        for cell in col_cells[1:]:
            val_str = str(cell.value or "")
            if header_val in wrap_cols:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                max_len = min(max(max_len, 45), 60)
            else:
                max_len = min(max(max_len, len(val_str)), 42)
        ws.column_dimensions[col_letter].width = max(max_len + 4, 12)


def export_delivery_package(conn, audit_res: dict, eval_res: dict):
    print("\n=== 3. EXPORTING DELIVERY PACKAGE ===")
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    LABELED_JSON_DIR.mkdir(parents=True, exist_ok=True)

    # 3.1 Export 6 tables to CSV and single Excel workbook
    excel_data_path = DELIVERY_DIR / "bizpulse_retail_10k.xlsx"
    with pd.ExcelWriter(excel_data_path, engine="openpyxl") as writer:
        for tbl in TABLES:
            df = pd.read_sql_query(f"SELECT * FROM {tbl} ORDER BY 1;", conn)
            csv_path = CSV_DIR / f"{tbl}.csv"
            df.to_csv(csv_path, index=False, encoding="utf-8-sig")

            sheet_name = tbl[:31]
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            style_worksheet(writer.sheets[sheet_name], wrap_cols={"definition", "sql_formula"})
            print(f"  - Exported {tbl} ({len(df):,} rows) -> CSV & Excel")

    # 3.2 Copy labeled JSONs & export text2sql_datasets_labeled.xlsx
    excel_eval_path = DELIVERY_DIR / "text2sql_datasets_labeled.xlsx"
    with pd.ExcelWriter(excel_eval_path, engine="openpyxl") as writer:
        for sheet_name, src_path in DATASET_FILES:
            shutil.copy2(src_path, LABELED_JSON_DIR / src_path.name)
            with open(src_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            df = pd.DataFrame(data)
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            style_worksheet(writer.sheets[sheet_name], wrap_cols={"question", "gold_sql"})
            print(f"  - Exported {src_path.name} ({len(df)} items) -> JSON & Excel")

    # 3.3 Write Vietnamese Data Audit Report
    df_sum = eval_res["summary_df"]
    report_path = DELIVERY_DIR / "data_audit_report.md"

    seg_lines = "\n".join(f"| {k} | {v:,} |" for k, v in audit_res["stats"]["segments"])
    city_lines = "\n".join(f"| {k} | {v:,} |" for k, v in audit_res["stats"]["cities"])
    chan_lines = "\n".join(f"| {k} | {v:,} |" for k, v in audit_res["stats"]["channels"])
    stat_lines = "\n".join(f"| {k} | {v:,} |" for k, v in audit_res["stats"]["statuses"])
    sample_lines = "\n".join(
        f"| {r[0]} | {r[1]} | `{r[2]}` | `{r[3]}` | {r[4]} | {r[5]} |"
        for r in audit_res["sample_customers"]
    )
    integrity_lines = "\n".join(
        f"| `{k}` | {v} | {'✅ PASS' if v == 0 else '❌ FAIL'} |"
        for k, v in audit_res["integrity"].items()
    )

    split_diff_table = pd.crosstab(df_sum["split"], df_sum["difficulty"]).to_markdown()
    split_intent_table = pd.crosstab(df_sum["split"], df_sum["intent_type"]).to_markdown()
    pii_count = int(df_sum["contains_pii"].sum())

    report_md = f"""# Báo Cáo Kiểm Định Dữ Liệu & Bộ Benchmark Text-to-SQL (BizPulse AI)

## 1. Tổng Quan Quy Mô Cơ Sở Dữ Liệu
- **Tổng số bản ghi trên 5 bảng nghiệp vụ:** **{audit_res['business_total']:,} bản ghi**
- **Số thuật ngữ nghiệp vụ (`business_glossary`):** **{audit_res['counts']['business_glossary']} thuật ngữ**

| Bảng dữ liệu | Số bản ghi thực tế | Trạng thái |
| :--- | :---: | :---: |
| `customers` | {audit_res['counts']['customers']:,} | ✅ Đạt chuẩn |
| `products` | {audit_res['counts']['products']:,} | ✅ Đạt chuẩn |
| `inventory` | {audit_res['counts']['inventory']:,} | ✅ Đạt chuẩn |
| `orders` | {audit_res['counts']['orders']:,} | ✅ Đạt chuẩn |
| `order_items` | {audit_res['counts']['order_items']:,} | ✅ Đạt chuẩn |
| `business_glossary` | {audit_res['counts']['business_glossary']:,} | ✅ Đạt chuẩn |

---

## 2. Thống Kê Phân Bố Dữ Liệu Nghiệp Vụ

### 2.1 Phân khúc Khách hàng (`customers`)
| Phân khúc | Số lượng |
| :--- | :---: |
{seg_lines}

### 2.2 Thành phố (`customers`)
| Thành phố | Số lượng |
| :--- | :---: |
{city_lines}

### 2.3 Kênh bán hàng (`orders`)
| Kênh bán | Số đơn hàng |
| :--- | :---: |
{chan_lines}

### 2.4 Trạng thái đơn hàng (`orders`) & Tồn kho (`inventory`)
| Trạng thái đơn hàng | Số đơn hàng |
| :--- | :---: |
{stat_lines}

- **Số mặt hàng sắp hết hàng (`stock_quantity <= reorder_point`):** **{audit_res['stats']['low_stock_count']} / {audit_res['counts']['inventory']}** sản phẩm.

---

## 3. Kiểm Tra Toàn Vẹn & Làm Sạch Dữ Liệu (Data Integrity)

| Tiêu chí kiểm tra | Số lỗi phát hiện | Kết quả |
| :--- | :---: | :---: |
{integrity_lines}

---

## 4. Mẫu Dữ Liệu Khách Hàng Tiếng Việt (5 Dòng Đầu Tiên)

| ID | Họ và tên | Email | Số điện thoại | Phân khúc | Thành phố |
| :---: | :--- | :--- | :--- | :---: | :--- |
{sample_lines}

---

## 5. Tổng Kết Bộ Dữ Liệu Text-to-SQL Gắn Nhãn (80 Câu Hỏi)
- **Tổng số mẫu:** **{eval_res['total_items']} câu hỏi** (0% trùng lặp giữa 3 tập `Few_Shot_15`, `Dev_Val_15`, `Test_50`).
- **Số câu chứa dữ liệu cá nhân (`contains_pii = true`):** **{pii_count} câu** (thuộc nhóm `Test_50`).
- **Kết quả chạy kiểm thử thực tế trên PostgreSQL (`bizpulse_readonly`):** **{eval_res['total_passed_sql']}/{eval_res['total_valid_sql']} ({eval_res['pass_rate']:.2f}%)** câu `valid_sql` thực thi thành công, không lỗi cú pháp và trả về dữ liệu hợp lệ.

### Phân bố theo Độ khó (Difficulty)
{split_diff_table}

### Phân bố theo Ý định (Intent Type)
{split_intent_table}
"""
    report_path.write_text(report_md, encoding="utf-8")
    print(f"  - Generated {report_path}")


def main():
    conn = psycopg2.connect(DATABASE_URL)
    ro_conn = psycopg2.connect(READ_ONLY_DATABASE_URL)
    try:
        audit_res = audit_database(conn)
        eval_res = verify_datasets(ro_conn)
        export_delivery_package(conn, audit_res, eval_res)
        print("\n=== ALL STEP 2 CHECKS & EXPORTS COMPLETED SUCCESSFULLY ===")
    finally:
        conn.close()
        ro_conn.close()


if __name__ == "__main__":
    main()
