import copy
import re

NAME_COL_KEYWORDS = (
    "full_name",
    "customer_name",
    "ten_kh",
    "khach_hang",
    "ho_ten",
    "hoten",
    "ten_khach_hang",
    "buyer_name",
)
NAME_EXCLUSION_TOKENS = {
    "product",
    "products",
    "san",
    "pham",
    "sp",
    "category",
    "categories",
    "danh",
    "muc",
    "warehouse",
    "kho",
    "channel",
    "kenh",
    "term",
    "table",
}
PII_COL_KEYWORDS = NAME_COL_KEYWORDS + ("email", "phone", "sdt")
PHONE_REGEX = re.compile(r"\b0[35789]\d{8}\b")


def _is_customer_name_col(col_lower: str) -> bool:
    if any(k in col_lower for k in NAME_COL_KEYWORDS):
        return True
    tokens = [t for t in re.split(r"[^a-z0-9]+", col_lower) if t]
    if any(t in ("name", "ten") for t in tokens) and not any(t in NAME_EXCLUSION_TOKENS for t in tokens):
        return True
    return False


def _mask_name(val: str) -> str:
    parts = [p for p in val.strip().split() if p]
    if not parts:
        return "***"
    if len(parts) == 1:
        return f"{parts[0][0]}***"
    return f"{parts[0][0]}*** {parts[-1][0]}***"


def mask_rows(
    columns: list[str], rows: list[dict], role: str
) -> tuple[list[dict], bool]:
    if role.strip().lower() == "admin":
        return (rows, False)

    new_rows = copy.deepcopy(rows)
    masked = False

    for row in new_rows:
        for col, val in list(row.items()):
            if not isinstance(val, str):
                continue
            col_lower = col.lower()

            if "email" in col_lower or "@" in val:
                row[col] = "***@***.com"
                masked = True
            elif "phone" in col_lower or "sdt" in col_lower or PHONE_REGEX.search(val):
                if PHONE_REGEX.fullmatch(val.strip()):
                    s = val.strip()
                    row[col] = s[:3] + "****" + s[-3:]
                elif "phone" in col_lower or "sdt" in col_lower:
                    row[col] = val[:3] + "****" + val[-3:] if len(val) >= 6 else "***"
                else:
                    row[col] = PHONE_REGEX.sub(
                        lambda m: m.group(0)[:3] + "****" + m.group(0)[-3:], val
                    )
                masked = True
            elif _is_customer_name_col(col_lower):
                row[col] = _mask_name(val)
                masked = True

    return (new_rows, masked)
