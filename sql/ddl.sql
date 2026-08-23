CREATE TABLE IF NOT EXISTS etl_runs (
    job_run TIMESTAMP NOT NULL PRIMARY KEY,
    query_text VARCHAR(255) NOT NULL,
    site_id VARCHAR(10) NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    status VARCHAR(20) NOT NULL,
    records_extracted INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS sellers (
    job_run TIMESTAMP NOT NULL,
    seller_id BIGINT NOT NULL,
    seller_nickname VARCHAR(255),
    PRIMARY KEY (job_run, seller_id),
    CONSTRAINT fk_sellers_run FOREIGN KEY (job_run)
        REFERENCES etl_runs(job_run)
);

CREATE TABLE IF NOT EXISTS currency_rates (
    job_run TIMESTAMP NOT NULL,
    from_currency VARCHAR(10) NOT NULL,
    to_currency VARCHAR(10) NOT NULL,
    rate NUMERIC(20,10) NOT NULL,
    PRIMARY KEY (job_run, from_currency, to_currency),
    CONSTRAINT fk_currency_run FOREIGN KEY (job_run)
        REFERENCES etl_runs(job_run)
);

CREATE TABLE IF NOT EXISTS items (
    job_run TIMESTAMP NOT NULL,
    item_id VARCHAR(40) NOT NULL,
    title TEXT NOT NULL,
    seller_id BIGINT NOT NULL,
    condition VARCHAR(30),
    price NUMERIC(18,2) NOT NULL,
    currency_id VARCHAR(10) NOT NULL,
    price_usd NUMERIC(18,2),
    is_price_outlier BOOLEAN NOT NULL DEFAULT FALSE,
    price_outlier_reason TEXT,
    sold_quantity INTEGER NOT NULL DEFAULT 0,
    available_quantity INTEGER,
    warranty_text TEXT,
    warranty_type TEXT,
    warranty_time TEXT,
    has_warranty BOOLEAN NOT NULL DEFAULT FALSE,
    shipping_mode VARCHAR(50),
    logistic_type VARCHAR(80),
    free_shipping BOOLEAN,
    local_pick_up BOOLEAN,
    store_pick_up BOOLEAN,
    shipping_methods JSONB,
    permalink TEXT,
    PRIMARY KEY (job_run, item_id),
    CONSTRAINT fk_items_run FOREIGN KEY (job_run)
        REFERENCES etl_runs(job_run),
    CONSTRAINT fk_items_seller FOREIGN KEY (job_run, seller_id)
        REFERENCES sellers(job_run, seller_id)
);

CREATE INDEX IF NOT EXISTS idx_items_job_seller ON items(job_run, seller_id);
CREATE INDEX IF NOT EXISTS idx_items_job_warranty ON items(job_run, has_warranty);

CREATE INDEX IF NOT EXISTS idx_items_job_price_outlier ON items(job_run, is_price_outlier);
