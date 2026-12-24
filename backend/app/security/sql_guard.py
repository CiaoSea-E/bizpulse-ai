import re

import sqlglot
from sqlglot import exp

MAX_ROWS = 500

ALLOWED_TABLES = frozenset(
    {"customers", "products", "inventory", "orders", "order_items", "business_glossary"}
)

# Hàm mà sqlglot không nhận diện được chỉ được chạy nếu có trong danh sách này. Nhờ vậy các hàm
# nguy hiểm (pg_sleep, set_config, query_to_xml, pg_read_file, dblink...) bị chặn mặc định.
ALLOWED_UNKNOWN_FUNCTIONS = frozenset(
    {
        "age",
        "cbrt",
        "div",
        "isfinite",
        "justify_days",
        "justify_hours",
        "justify_interval",
        "make_date",
        "make_interval",
        "make_timestamp",
        "num_nonnulls",
        "num_nulls",
        "regexp_count",
        "regexp_match",
        "scale",
        "trim_scale",
        "unaccent",
        "width_bucket",
    }
)

BLOCKED_NODE_TYPES = (
    exp.Delete,
    exp.Update,
    exp.Insert,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Grant,
    exp.Copy,
    exp.Into,
    exp.Lock,
)

FORBIDDEN_KEYWORD_RE = re.compile(
    r"\b(DELETE|UPDATE|INSERT|DROP|ALTER|TRUNCATE|GRANT|REVOKE|COPY|EXECUTE|CALL)\b",
    re.IGNORECASE,
)


def _strip_string_literals(sql: str) -> str:
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


def _enforce_row_limit(stmt: exp.Query) -> exp.Query:
    """Keep a literal LIMIT/FETCH within MAX_ROWS; replace anything else (ALL, NULL, expressions)."""
    node = stmt.args.get("limit")
    count = None
    if isinstance(node, exp.Limit):
        count = node.expression
    elif isinstance(node, exp.Fetch):
        options = node.args.get("limit_options")
        if not (options and (options.args.get("percent") or options.args.get("with_ties"))):
            count = node.args.get("count")

    rows = MAX_ROWS
    if isinstance(count, exp.Literal) and count.is_int:
        rows = min(int(count.this), MAX_ROWS)
    stmt.set("limit", exp.Limit(expression=exp.Literal.number(rows)))
    return stmt


def _find_forbidden_reference(stmt: exp.Query) -> str:
    cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE)}
    for table in stmt.find_all(exp.Table):
        if isinstance(table.this, exp.Func):
            continue
        name, schema = table.name.lower(), table.db.lower()
        if table.catalog or schema not in ("", "public"):
            return f"Không được truy cập schema ngoài phạm vi: {table.sql(dialect='postgres')}."
        if name in ALLOWED_TABLES or (not schema and name in cte_names):
            continue
        return f"Không được truy cập bảng: {table.name}."

    for func in stmt.find_all(exp.Anonymous):
        if func.name.lower() not in ALLOWED_UNKNOWN_FUNCTIONS:
            return f"Hàm không được phép sử dụng: {func.name}."
    return ""


def validate_and_sanitize_sql(sql: str) -> tuple[bool, str, str]:
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        return (False, "", "Câu lệnh SQL trống.")

    if FORBIDDEN_KEYWORD_RE.search(_strip_string_literals(cleaned)):
        return (False, "", "Phát hiện từ khóa bị cấm (chỉ cho phép truy vấn đọc SELECT).")

    try:
        stmts = sqlglot.parse(cleaned, read="postgres")
    except Exception as e:
        return (False, "", f"Lỗi cú pháp SQL: {e}")

    if len(stmts) != 1 or stmts[0] is None:
        return (False, "", "Chỉ cho phép duy nhất một câu lệnh SELECT.")

    stmt = stmts[0]
    if not isinstance(stmt, (exp.Select, exp.Union)):
        return (False, "", "Chỉ cho phép truy vấn đọc SELECT hoặc UNION.")

    for node in stmt.walk():
        if isinstance(node, BLOCKED_NODE_TYPES):
            return (False, "", f"Phát hiện thao tác bị cấm trong cây cú pháp: {type(node).__name__}.")

    reason = _find_forbidden_reference(stmt)
    if reason:
        return (False, "", reason)

    return (True, _enforce_row_limit(stmt).sql(dialect="postgres"), "")


def reads_customer_pii(sql: str) -> bool:
    """Whether a (validated) query touches customer PII columns, regardless of output aliases."""
    try:
        stmt = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return True
    if not any(t.name.lower() == "customers" for t in stmt.find_all(exp.Table)):
        return False
    if any(c.name.lower() in ("full_name", "email", "phone") for c in stmt.find_all(exp.Column)):
        return True
    return any(not isinstance(s.parent, exp.Count) for s in stmt.find_all(exp.Star))
