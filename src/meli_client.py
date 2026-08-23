from __future__ import annotations

import logging
import time
from typing import Iterable

import requests

logger = logging.getLogger(__name__)


class MercadoLibreHTTPError(RuntimeError):
    def __init__(self, status_code: int, url: str, body: str = ""):
        self.status_code = status_code
        self.url = url
        self.body = body
        super().__init__(f"HTTP {status_code} al consultar {url}: {body[:500]}")


class MercadoLibreClient:
    def __init__(self, api_cfg: dict, access_token: str | None = None):
        self.base_url = api_cfg["base_url"].rstrip("/")
        self.site_id = api_cfg["site_id"]
        self.search_endpoint = api_cfg["search_endpoint"]
        self.products_search_endpoint = api_cfg.get("products_search_endpoint", "/products/search")
        self.product_items_endpoint = api_cfg.get("product_items_endpoint", "/products/{product_id}/items")
        self.items_endpoint = api_cfg["items_endpoint"]
        self.currency_conversion_endpoint = api_cfg["currency_conversion_endpoint"]
        self.timeout = api_cfg.get("timeout_seconds", 20)
        self.retries = api_cfg.get("retries", 3)
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})
        if access_token:
            self.session.headers.update({"Authorization": f"Bearer {access_token}"})

    def _get(self, path: str, params: dict | None = None) -> dict | list:
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None

        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)

                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "2"))
                    time.sleep(retry_after)
                    continue

                if response.status_code in {400, 401, 403, 404}:
                    raise MercadoLibreHTTPError(response.status_code, response.url, response.text)

                response.raise_for_status()
                return response.json()

            except MercadoLibreHTTPError:
                raise
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(2 ** (attempt - 1))

        raise RuntimeError(f"Falha ao consultar {url}: {last_error}") from last_error

    def search_items(self, query: str, condition: str, page_size: int, max_records: int) -> list[dict]:
        try:
            return self._search_marketplace_items(query, condition, page_size, max_records)
        except MercadoLibreHTTPError as exc:
            if exc.status_code != 403:
                raise
            logger.warning(
                "Marketplace search retornou HTTP 403; ativando fallback de catálogo. endpoint=%s",
                exc.url,
            )
            return self._search_items_via_catalog(query, condition, page_size, max_records)

    def _search_marketplace_items(
        self, query: str, condition: str, page_size: int, max_records: int
    ) -> list[dict]:
        endpoint = self.search_endpoint.format(site_id=self.site_id)
        items: list[dict] = []
        offset = 0

        while len(items) < max_records:
            limit = min(page_size, max_records - len(items))
            payload = self._get(
                endpoint,
                params={
                    "q": query,
                    "condition": condition,
                    "limit": limit,
                    "offset": offset,
                },
            )
            results = payload.get("results", [])
            if not results:
                break

            items.extend(results)
            offset += len(results)
            total = int(payload.get("paging", {}).get("total", len(items)))
            if offset >= total or len(results) < limit:
                break

        return items[:max_records]

    def _search_items_via_catalog(
        self, query: str, condition: str, page_size: int, max_records: int
    ) -> list[dict]:
        discovered: dict[str, dict] = {}
        offset = 0
        catalog_checked = 0
        catalog_limit = max(max_records, page_size)

        while len(discovered) < max_records and catalog_checked < catalog_limit:
            limit = min(page_size, catalog_limit - catalog_checked)
            payload = self._get(
                self.products_search_endpoint,
                params={
                    "site_id": self.site_id,
                    "status": "active",
                    "q": query,
                    "limit": limit,
                    "offset": offset,
                },
            )
            products = payload.get("results", [])
            if not products:
                break

            for product in products:
                product_id = product.get("id") or product.get("catalog_product_id")
                if not product_id:
                    continue
                catalog_checked += 1

                try:
                    listing_payload = self._get(
                        self.product_items_endpoint.format(product_id=product_id)
                    )
                except MercadoLibreHTTPError as exc:
                    if exc.status_code == 404:
                        continue
                    raise

                for listing in listing_payload.get("results", []):
                    item_id = listing.get("item_id") or listing.get("id")
                    if not item_id:
                        continue
                    if condition and listing.get("condition") not in {None, condition}:
                        continue

                    normalized = dict(listing)
                    normalized["id"] = item_id
                    normalized.setdefault("catalog_product_name", product.get("name"))
                    discovered[item_id] = normalized
                    if len(discovered) >= max_records:
                        break

                if len(discovered) >= max_records:
                    break

            offset += len(products)
            total = int(payload.get("paging", {}).get("total", offset))
            if offset >= total or len(products) < limit:
                break

        if not discovered:
            raise RuntimeError(
                "El endpoint /sites/{site_id}/search devolvió HTTP 403 y el fallback "
                "por catálogo no encontró publicaciones reales. /products/search funciona, "
                "pero no es válido inventar seller_id/ventas a partir de productos de catálogo. "
                "Revisar habilitación del endpoint de search o ejecutar con una app/cuenta que "
                "tenga acceso a publicaciones.".format(site_id=self.site_id)
            )

        logger.info(
            "Fallback de catálogo | productos_verificados=%s | publicaciones_descubiertas=%s",
            catalog_checked,
            len(discovered),
        )
        return list(discovered.values())[:max_records]

    def get_item_details(self, item_ids: Iterable[str], batch_size: int = 20) -> dict[str, dict]:
        ids = list(item_ids)
        details: dict[str, dict] = {}

        for start in range(0, len(ids), batch_size):
            batch = ids[start:start + batch_size]
            payload = self._get(self.items_endpoint, params={"ids": ",".join(batch)})
            if not isinstance(payload, list):
                continue
            for entry in payload:
                body = entry.get("body", entry) if isinstance(entry, dict) else {}
                item_id = body.get("id")
                if item_id:
                    details[item_id] = body
        return details

    def get_conversion_rate(self, source_currency: str, target_currency: str) -> float:
        if source_currency == target_currency:
            return 1.0
        payload = self._get(
            self.currency_conversion_endpoint,
            params={"from": source_currency, "to": target_currency},
        )
        rate = payload.get("rate", payload.get("ratio"))
        if rate is None:
            raise RuntimeError(f"Resposta de câmbio sem rate/ratio: {payload}")
        return float(rate)
