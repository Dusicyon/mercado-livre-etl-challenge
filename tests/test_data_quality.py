from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from etl import flag_price_outliers


def test_flag_price_outliers_preserves_value_and_flags_extreme_high_price():
    rows = [
        {"price_usd": Decimal("700.00"), "is_price_outlier": False, "price_outlier_reason": None},
        {"price_usd": Decimal("750.00"), "is_price_outlier": False, "price_outlier_reason": None},
        {"price_usd": Decimal("800.00"), "is_price_outlier": False, "price_outlier_reason": None},
        {"price_usd": Decimal("850.00"), "is_price_outlier": False, "price_outlier_reason": None},
        {"price_usd": Decimal("900.00"), "is_price_outlier": False, "price_outlier_reason": None},
        {"price_usd": Decimal("667110.00"), "is_price_outlier": False, "price_outlier_reason": None},
    ]

    flag_price_outliers(rows)

    assert rows[-1]["price_usd"] == Decimal("667110.00")
    assert rows[-1]["is_price_outlier"] is True
    assert rows[-1]["price_outlier_reason"].startswith("above_iqr_bound:")
    assert all(r["is_price_outlier"] is False for r in rows[:-1])
