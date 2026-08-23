from __future__ import annotations

import json
from datetime import datetime
import psycopg


class Database:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def ensure_schema_updates(self) -> None:
        with psycopg.connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS is_price_outlier BOOLEAN NOT NULL DEFAULT FALSE")
                cur.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS price_outlier_reason TEXT")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_items_job_price_outlier ON items(job_run, is_price_outlier)")

    def create_run(self, job_run: datetime, query: str, site_id: str) -> None:
        with psycopg.connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    UPDATE etl_runs
                    SET finished_at = CURRENT_TIMESTAMP,
                        status = %s,
                        records_extracted = %s,
                        error_message = %s
                    WHERE job_run = %s
                        INSERT INTO sellers(job_run, seller_id, seller_nickname)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (job_run, seller_id) DO NOTHING
                        INSERT INTO currency_rates(job_run, from_currency, to_currency, rate)
                        VALUES (%s, %s, 'USD', %s)
                        ON CONFLICT (job_run, from_currency, to_currency) DO UPDATE SET rate = EXCLUDED.rate
                        INSERT INTO items(
                            job_run, item_id, title, seller_id, condition,
                            price, currency_id, price_usd, is_price_outlier, price_outlier_reason, sold_quantity, available_quantity,
                            warranty_text, warranty_type, warranty_time, has_warranty,
                            shipping_mode, logistic_type, free_shipping,
                            local_pick_up, store_pick_up, shipping_methods, permalink
                        ) VALUES (
                            %(job_run)s, %(item_id)s, %(title)s, %(seller_id)s, %(condition)s,
                            %(price)s, %(currency_id)s, %(price_usd)s, %(is_price_outlier)s, %(price_outlier_reason)s, %(sold_quantity)s, %(available_quantity)s,
                            %(warranty_text)s, %(warranty_type)s, %(warranty_time)s, %(has_warranty)s,
                            %(shipping_mode)s, %(logistic_type)s, %(free_shipping)s,
                            %(local_pick_up)s, %(store_pick_up)s, %(shipping_methods)s::jsonb, %(permalink)s
                        )
                        ON CONFLICT (job_run, item_id) DO NOTHING
                        """,
                        {
                            **r,
                            "job_run": job_run,
                            "shipping_methods": json.dumps(r.get("shipping_methods") or []),
                        },
                    )
