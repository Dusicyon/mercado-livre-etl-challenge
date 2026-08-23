
SELECT
    seller_id,
    COUNT(*) AS publication_count
FROM items
WHERE job_run = :job_run
GROUP BY seller_id
HAVING COUNT(*) > 1
ORDER BY publication_count DESC, seller_id;

SELECT
    seller_id,
    COUNT(*) AS publications,
    SUM(sold_quantity) AS total_sold_quantity,
    ROUND(AVG(sold_quantity)::numeric, 2) AS avg_sales_per_publication
FROM items
WHERE job_run = :job_run
GROUP BY seller_id
ORDER BY avg_sales_per_publication DESC;

WITH sales_by_seller AS (
    SELECT seller_id, SUM(sold_quantity) AS seller_sales
    FROM items
    WHERE job_run = :job_run
    GROUP BY seller_id
)
SELECT ROUND(AVG(seller_sales)::numeric, 2) AS avg_sales_per_seller
FROM sales_by_seller;

SELECT
    ROUND(AVG(price_usd)::numeric, 2) AS average_price_usd_raw,
    ROUND(AVG(price_usd) FILTER (WHERE NOT is_price_outlier)::numeric, 2) AS average_price_usd_without_outliers,
    COUNT(*) FILTER (WHERE is_price_outlier) AS flagged_price_outliers
FROM items
WHERE job_run = :job_run
  AND price_usd IS NOT NULL;

SELECT
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE has_warranty)
        / NULLIF(COUNT(*), 0),
        2
    ) AS warranty_percentage
FROM items
WHERE job_run = :job_run;

SELECT
    shipping_mode,
    logistic_type,
    free_shipping,
    local_pick_up,
    store_pick_up,
    COUNT(*) AS publications
FROM items
WHERE job_run = :job_run
GROUP BY shipping_mode, logistic_type, free_shipping, local_pick_up, store_pick_up
ORDER BY publications DESC;
