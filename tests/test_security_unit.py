import base64
import json
import sys
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend.app.security.auth import (  # noqa: E402
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from backend.app.security.pii_masker import mask_rows  # noqa: E402
from backend.app.security.sql_guard import validate_and_sanitize_sql  # noqa: E402

# ---------------------------------------------------------------------------
# sql_guard tests
# ---------------------------------------------------------------------------

def test_sql_guard_allows_select_and_adds_limit_500():
    ok, sanitized, err = validate_and_sanitize_sql("SELECT * FROM customers")
    assert ok is True
    assert err == ""
    assert "LIMIT 500" in sanitized.upper()


def test_sql_guard_caps_large_limit_to_500():
    ok, sanitized, err = validate_and_sanitize_sql("SELECT order_id FROM orders LIMIT 9999")
    assert ok is True
    assert err == ""
    assert "LIMIT 500" in sanitized.upper()
    assert "9999" not in sanitized


def test_sql_guard_allows_cte_and_union():
    cte_sql = "WITH t AS (SELECT order_id, total_amount FROM orders) SELECT * FROM t"
    ok_cte, san_cte, err_cte = validate_and_sanitize_sql(cte_sql)
    assert ok_cte is True, err_cte
    assert "LIMIT 500" in san_cte.upper()

    union_sql = "SELECT product_id FROM products UNION SELECT product_id FROM inventory"
    ok_union, san_union, err_union = validate_and_sanitize_sql(union_sql)
    assert ok_union is True, err_union
    assert "LIMIT 500" in san_union.upper()


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DELETE FROM orders WHERE order_id = 1;",
        "UPDATE products SET unit_price = 0;",
        "INSERT INTO customers (full_name) VALUES ('x');",
        "DROP TABLE orders;",
        "TRUNCATE TABLE order_items;",
        "SELECT 1; DROP TABLE orders;",
        "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d;",
    ],
)
def test_sql_guard_blocks_dangerous_queries(bad_sql):
    ok, sanitized, err = validate_and_sanitize_sql(bad_sql)
    assert ok is False
    assert sanitized == ""
    assert err != ""


# ---------------------------------------------------------------------------
# pii_masker tests
# ---------------------------------------------------------------------------

def test_pii_masker_admin_sees_unmasked():
    cols = ["full_name", "email", "phone", "product_name"]
    rows = [
        {
            "full_name": "Phạm Trung Kiên",
            "email": "trungkien.pham85@gmail.com",
            "phone": "0787078673",
            "product_name": "Tai nghe Bluetooth Pro X",
        }
    ]
    out, masked = mask_rows(cols, rows, "admin")
    assert masked is False
    assert out[0] == rows[0]


def test_pii_masker_analyst_masks_email_and_phone_including_alias():
    cols = ["email_kh", "lien_he"]
    rows = [{"email_kh": "lan.nguyen@gmail.com", "lien_he": "SĐT khách: 0912345678"}]
    out, masked = mask_rows(cols, rows, "analyst")
    assert masked is True
    assert out[0]["email_kh"] == "***@***.com"
    assert "0912345678" not in out[0]["lien_he"]
    assert "091****678" in out[0]["lien_he"]


@pytest.mark.parametrize(
    "alias",
    ["full_name", "customer_name", "ten_kh", "khach_hang", "ho_ten"],
)
def test_pii_masker_analyst_masks_customer_name_aliases(alias):
    rows = [{alias: "Nguyễn Minh Quân"}]
    out, masked = mask_rows([alias], rows, "analyst")
    assert masked is True
    assert out[0][alias] != "Nguyễn Minh Quân"
    assert "***" in out[0][alias]


def test_pii_masker_does_not_mask_product_name_or_category():
    cols = ["product_name", "category"]
    rows = [{"product_name": "Chuột không dây Silent", "category": "Phụ kiện công nghệ"}]
    out, masked = mask_rows(cols, rows, "analyst")
    assert masked is False
    assert out[0]["product_name"] == "Chuột không dây Silent"
    assert out[0]["category"] == "Phụ kiện công nghệ"


# ---------------------------------------------------------------------------
# auth tests
# ---------------------------------------------------------------------------

def test_auth_hash_and_verify_password():
    hashed = hash_password("BizPulse@2026")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("BizPulse@2026", hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_auth_create_and_decode_valid_token():
    token = create_access_token("analyst@bizpulse.vn", "analyst", "Chuyên viên", expires_hours=1)
    claims = decode_access_token(token)
    assert claims["email"] == "analyst@bizpulse.vn"
    assert claims["role"] == "analyst"
    assert claims["full_name"] == "Chuyên viên"


def test_auth_rejects_tampered_role_payload():
    token = create_access_token("analyst@bizpulse.vn", "analyst", "Chuyên viên", expires_hours=1)
    header_seg, payload_seg, sig_seg = token.split(".")
    padding = "=" * (-len(payload_seg) % 4)
    payload = json.loads(base64.urlsafe_b64decode(payload_seg + padding).decode("utf-8"))
    payload["role"] = "admin"
    new_payload = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    tampered = f"{header_seg}.{new_payload}.{sig_seg}"
    with pytest.raises(ValueError):
        decode_access_token(tampered)


def test_auth_rejects_wrong_signature():
    token = create_access_token("analyst@bizpulse.vn", "analyst", "Chuyên viên", expires_hours=1)
    header_seg, payload_seg, _ = token.split(".")
    bad_token = f"{header_seg}.{payload_seg}.invalid_signature_value"
    with pytest.raises(ValueError):
        decode_access_token(bad_token)


def test_auth_rejects_expired_token():
    expired = create_access_token("analyst@bizpulse.vn", "analyst", "Chuyên viên", expires_hours=-1)
    with pytest.raises(ValueError):
        decode_access_token(expired)
