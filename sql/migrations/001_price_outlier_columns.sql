ALTER TABLE items ADD COLUMN IF NOT EXISTS is_price_outlier BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE items ADD COLUMN IF NOT EXISTS price_outlier_reason TEXT;
CREATE INDEX IF NOT EXISTS idx_items_job_price_outlier ON items(job_run, is_price_outlier);
