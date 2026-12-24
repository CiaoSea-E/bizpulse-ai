import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.agents.nodes import _build_full_summary  # noqa: E402
from backend.app.core.llm import _is_retryable_status  # noqa: E402
from backend.app.security.pii_masker import mask_rows  # noqa: E402


class _FakeHttpError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def test_pii_masker_token_boundary_avoids_false_positives_and_negatives():
    cols = [
        "content",
        "retention_status",
        "potential_tier",
        "display_name",
        "responsible_name",
        "product_name",
        "full_name",
    ]
    rows = [
        {
            "content": "Khuyến mãi tháng 11",
            "retention_status": "active",
            "potential_tier": "VIP",
            "display_name": "Nguyễn Minh Quân",
            "responsible_name": "Trần Thu Trang",
            "product_name": "Tai nghe Bluetooth Pro X",
            "full_name": "Phạm Đức Anh",
        }
    ]
    masked, was_masked = mask_rows(cols, rows, role="analyst")
    assert was_masked is True
    r = masked[0]
    assert r["content"] == "Khuyến mãi tháng 11"
    assert r["retention_status"] == "active"
    assert r["potential_tier"] == "VIP"
    assert r["product_name"] == "Tai nghe Bluetooth Pro X"
    assert r["display_name"] == "N*** Q***"
    assert r["responsible_name"] == "T*** T***"
    assert r["full_name"] == "P*** A***"


def test_build_full_summary_includes_min_max_labels_diffs_and_omits_bad_sums():
    cols = ["product_name", "channel", "total_quantity_sold", "total_stock", "gross_margin_pct", "avg_discount_rate"]
    rows = [
        {
            "product_name": "Tai nghe Pro",
            "channel": "Shopee",
            "total_quantity_sold": 100,
            "total_stock": 20,
            "gross_margin_pct": 30.5,
            "avg_discount_rate": 5.0,
        },
        {
            "product_name": "Tai nghe Pro",
            "channel": "Lazada",
            "total_quantity_sold": 40,
            "total_stock": 20,
            "gross_margin_pct": 25.0,
            "avg_discount_rate": 8.0,
        },
        {
            "product_name": "Chuột Silent",
            "channel": "Shopee",
            "total_quantity_sold": 80,
            "total_stock": 50,
            "gross_margin_pct": 35.0,
            "avg_discount_rate": 4.0,
        },
        {
            "product_name": "Chuột Silent",
            "channel": "Website",
            "total_quantity_sold": 10,
            "total_stock": 50,
            "gross_margin_pct": 28.0,
            "avg_discount_rate": 6.0,
        },
    ]
    summary = _build_full_summary(cols, rows)
    assert "max=100.00 (Tai nghe Pro)" in summary
    assert "min=10.00 (Chuột Silent)" in summary
    assert "max-min=90.00" in summary
    assert "top1-top2=20.00" in summary
    assert "sum=230.00" in summary
    # Non-summable columns must NOT emit numeric sum=
    for bad_col in ("total_stock", "gross_margin_pct", "avg_discount_rate"):
        line = next(ln for ln in summary.splitlines() if f"`{bad_col}`" in ln)
        assert "KHÔNG_CỘNG_DỒN" in line


def test_build_full_summary_warns_on_500_row_limit():
    cols = ["product_name", "total_quantity_sold"]
    rows = [{"product_name": f"SP {i}", "total_quantity_sold": i} for i in range(500)]
    summary = _build_full_summary(cols, rows)
    assert "CẢNH BÁO" in summary
    assert "500 dòng" in summary


def test_llm_is_retryable_status_handles_json_validate_failed():
    exc = _FakeHttpError(
        "Error code: 400 - {'error': {'code': 'json_validate_failed', 'message': 'Failed to validate JSON'}}",
        status_code=400,
    )
    should_fallback, is_429 = _is_retryable_status(exc)
    assert should_fallback is True
    assert is_429 is False
