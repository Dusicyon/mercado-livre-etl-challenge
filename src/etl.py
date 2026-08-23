from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
from statistics import quantiles

from config import load_settings
from db import Database
from meli_client import MercadoLibreClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


def sale_term_value(sale_terms: list[dict], term_id: str) -> str | None:
    for term in sale_terms or []:
        if term.get("id") == term_id:
            return term.get("value_name") or term.get("value_id")
    return None


def transform_item(search_item: dict, detail: dict, rate: float) -> dict:
    source = {**search_item, **detail}
    seller_raw = search_item.get("seller") or detail.get("seller") or {}
    seller_id = source.get("seller_id") or seller_raw.get("id")
    if seller_id is None:
        raise ValueError(f"Item {source.get('id')} sem seller_id")

    shipping = source.get("shipping") or {}
    sale_terms = source.get("sale_terms") or []
    warranty_text = source.get("warranty")
    warranty_type = sale_term_value(sale_terms, "WARRANTY_TYPE")
    warranty_time = sale_term_value(sale_terms, "WARRANTY_TIME")
    has_warranty = bool(warranty_text or warranty_type or warranty_time)

    price = Decimal(str(source.get("price", 0)))
    price_usd = (price * Decimal(str(rate))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    title = (
        source.get("title")
        or source.get("name")
        or source.get("catalog_product_name")
        or f"Item {source['id']}"
    )

    return {
        "item_id": source["id"],
        "title": title,
        "seller_id": int(seller_id),
        "seller_nickname": seller_raw.get("nickname"),
        "condition": source.get("condition"),
        "price": price,
        "currency_id": source.get("currency_id", "ARS"),
        "price_usd": price_usd,
        "is_price_outlier": False,
        "price_outlier_reason": None,
        "sold_quantity": int(source.get("sold_quantity") or 0),
        "available_quantity": source.get("available_quantity"),
        "warranty_text": warranty_text,
        "warranty_type": warranty_type,
        "warranty_time": warranty_time,
        "has_warranty": has_warranty,
        "shipping_mode": shipping.get("mode"),
        "logistic_type": shipping.get("logistic_type"),
        "free_shipping": shipping.get("free_shipping"),
        "local_pick_up": shipping.get("local_pick_up"),
        "store_pick_up": shipping.get("store_pick_up"),
        "shipping_methods": shipping.get("methods", []),
        "permalink": source.get("permalink"),
    }


def flag_price_outliers(rows: list[dict], iqr_multiplier: Decimal = Decimal("3")) -> None:
    values = sorted(
        Decimal(str(r["price_usd"]))
        for r in rows
        if r.get("price_usd") is not None
    )
    if len(values) < 4:
        return

    q1_raw, _, q3_raw = quantiles(values, n=4, method="inclusive")
    q1 = Decimal(str(q1_raw))
    q3 = Decimal(str(q3_raw))
    iqr = q3 - q1
    lower = q1 - (iqr_multiplier * iqr)
    upper = q3 + (iqr_multiplier * iqr)

    for row in rows:
        value = row.get("price_usd")
        if value is None:
            continue
        value = Decimal(str(value))
        if value < lower:
            row["is_price_outlier"] = True
            row["price_outlier_reason"] = f"below_iqr_bound:{lower.quantize(Decimal('0.01'))}"
        elif value > upper:
            row["is_price_outlier"] = True
            row["price_outlier_reason"] = f"above_iqr_bound:{upper.quantize(Decimal('0.01'))}"


def run() -> None:
    settings = load_settings()
    job_run = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    query = settings.etl["query"]
    db = Database(settings.db_dsn)
    client = MercadoLibreClient(settings.api, settings.access_token)

    db.ensure_schema_updates()
    db.create_run(job_run, query, settings.api["site_id"])
    row_count = 0
    try:
        logger.info("Extract | query=%s | job_run=%s", query, job_run.isoformat())
        search_items = client.search_items(
            query=query,
            condition=settings.etl["condition"],
            page_size=int(settings.etl["page_size"]),
            max_records=int(settings.etl["max_records"]),
        )

        search_items = [x for x in search_items if x.get("condition") == "new"]
        item_ids = [x["id"] for x in search_items]
        details = client.get_item_details(
            item_ids,
            batch_size=int(settings.etl.get("detail_batch_size", 20)),
        )

        currencies = {x.get("currency_id", "ARS") for x in search_items}
        rates = {
            currency: client.get_conversion_rate(currency, settings.etl["target_currency"])
            for currency in currencies
        }

        rows = []
        for item in search_items:
            detail = details.get(item["id"], {})
            currency = detail.get("currency_id") or item.get("currency_id", "ARS")
            rows.append(transform_item(item, detail, rates[currency]))

        flag_price_outliers(rows)
        outlier_count = sum(1 for r in rows if r.get("is_price_outlier"))
        logger.info("Data Quality | price_outliers=%s", outlier_count)

        logger.info("Load | rows=%s", len(rows))
        db.load(job_run, rows, rates)
        row_count = len(rows)
        db.finish_run(job_run, "SUCCESS", row_count)
        logger.info("ETL concluído | job_run=%s | rows=%s", job_run.isoformat(), row_count)
    except Exception as exc:
        logger.exception("ETL falhou")
        db.finish_run(job_run, "FAILED", row_count, str(exc)[:4000])
        raise


if __name__ == "__main__":
    run()
