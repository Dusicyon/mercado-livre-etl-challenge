from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from meli_client import MercadoLibreClient, MercadoLibreHTTPError


def test_search_falls_back_to_catalog_on_403(monkeypatch):
    cfg = {
        "base_url": "https://api.mercadolibre.com",
        "site_id": "MLA",
        "search_endpoint": "/sites/{site_id}/search",
        "products_search_endpoint": "/products/search",
        "product_items_endpoint": "/products/{product_id}/items",
        "items_endpoint": "/items",
        "currency_conversion_endpoint": "/currency_conversions/search",
        "retries": 1,
    }
    client = MercadoLibreClient(cfg, "fake-token")

    def fake_get(path, params=None):
        if path == "/sites/MLA/search":
            raise MercadoLibreHTTPError(403, "https://api.mercadolibre.com/sites/MLA/search", "forbidden")
        if path == "/products/search":
            return {
                "paging": {"total": 1},
                "results": [{"id": "MLA-CATALOG-1", "name": "Samsung Galaxy S24"}],
            }
        if path == "/products/MLA-CATALOG-1/items":
            return {
                "results": [
                    {
                        "item_id": "MLA123456789",
                        "seller_id": 123,
                        "condition": "new",
                        "price": 1000,
                        "currency_id": "ARS",
                    }
                ]
            }
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(client, "_get", fake_get)
    result = client.search_items("Samsung Galaxy S24", "new", 50, 200)

    assert len(result) == 1
    assert result[0]["id"] == "MLA123456789"
    assert result[0]["seller_id"] == 123


def test_catalog_fallback_carries_product_name_when_listing_has_no_title(monkeypatch):
    cfg = {
        "base_url": "https://api.mercadolibre.com", "site_id": "MLA",
        "search_endpoint": "/sites/{site_id}/search", "products_search_endpoint": "/products/search",
        "product_items_endpoint": "/products/{product_id}/items", "items_endpoint": "/items",
        "currency_conversion_endpoint": "/currency_conversions/search", "retries": 1,
    }
    client = MercadoLibreClient(cfg, "fake-token")
    def fake_get(path, params=None):
        if path == "/sites/MLA/search":
            raise MercadoLibreHTTPError(403, "u", "forbidden")
        if path == "/products/search":
            return {"paging": {"total": 1}, "results": [{"id": "P1", "name": "Samsung Galaxy S24 Ultra"}]}
        if path == "/products/P1/items":
            return {"results": [{"item_id": "MLA9", "seller_id": 1, "condition": "new", "price": 1, "currency_id": "ARS"}]}
        raise AssertionError(path)
    monkeypatch.setattr(client, "_get", fake_get)
    result = client.search_items("Samsung Galaxy S24", "new", 50, 10)
    assert result[0]["catalog_product_name"] == "Samsung Galaxy S24 Ultra"
