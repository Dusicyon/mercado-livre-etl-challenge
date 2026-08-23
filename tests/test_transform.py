from decimal import Decimal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from etl import transform_item


def test_transform_item_extracts_warranty_shipping_and_usd_price():
    search_item = {
        "id": "MLA1",
        "title": "Samsung Galaxy S24",
        "seller": {"id": 123},
        "condition": "new",
        "price": 1000,
        "currency_id": "ARS",
        "sold_quantity": 7,
    }
    detail = {
        "id": "MLA1",
        "seller_id": 123,
        "sale_terms": [
            {"id": "WARRANTY_TYPE", "value_name": "Garantía de fábrica"},
            {"id": "WARRANTY_TIME", "value_name": "12 meses"},
        ],
        "shipping": {
            "mode": "me2",
            "logistic_type": "cross_docking",
            "free_shipping": True,
            "local_pick_up": False,
            "store_pick_up": False,
            "methods": [],
        },
    }
    row = transform_item(search_item, detail, 0.001)
    assert row["has_warranty"] is True
    assert row["shipping_mode"] == "me2"
    assert row["price_usd"] == Decimal("1.00")


def test_transform_item_uses_catalog_name_when_title_is_missing():
    search_item = {
        "id": "MLA2",
        "catalog_product_name": "Samsung Galaxy S24 Ultra 256 GB",
        "seller_id": 456,
        "condition": "new",
        "price": 1500000,
        "currency_id": "ARS",
    }
    row = transform_item(search_item, {}, 0.00066711)
    assert row["title"] == "Samsung Galaxy S24 Ultra 256 GB"
