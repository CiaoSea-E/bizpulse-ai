import re

import sqlglot
from sqlglot import exp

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
)

FORBIDDEN_KEYWORD_RE = re.compile(
    r"\b(DELETE|UPDATE|INSERT|DROP|ALTER|TRUNCATE|GRANT|REVOKE|COPY|EXECUTE|CALL)\b",
    re.IGNORECASE,
)


def _strip_string_literals(sql: str) -> str:
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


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

    limit_node = stmt.args.get("limit")
    if limit_node is None:
        stmt = stmt.limit(500)
    else:
        limit_expr = limit_node.expression
        if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
            if int(limit_expr.this) > 500:
                stmt.set("limit", exp.Limit(expression=exp.Literal.number(500)))

    return (True, stmt.sql(dialect="postgres"), "")
