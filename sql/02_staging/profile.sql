\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT staging.assert_keys();
SELECT source_table, field, reason, count(*) FROM staging.issues
GROUP BY 1,2,3 ORDER BY 1,2,3;

SELECT count(*) FILTER (WHERE o.order_id IS NULL) AS orphan_items,
       count(*) FILTER (WHERE s.seller_id IS NULL) AS unmatched_seller_items,
       CASE WHEN count(i.price)=count(*) THEN sum(i.price) END AS item_value,
       CASE WHEN count(i.freight_value)=count(*) THEN sum(i.freight_value) END AS freight
FROM staging.items i
LEFT JOIN staging.orders o USING (order_id)
LEFT JOIN staging.sellers s USING (seller_id);

SELECT count(*) AS orders, count(*) FILTER (WHERE item_count = 0) AS no_items,
       count(*) FILTER (WHERE seller_count > 1) AS multi_seller,
       count(*) FILTER (WHERE order_status='delivered' AND order_delivered_customer_date IS NULL) AS delivered_no_time,
       count(*) FILTER (WHERE order_approved_at < order_purchase_timestamp) AS approval_before_purchase,
       count(*) FILTER (WHERE order_delivered_carrier_date < order_approved_at) AS carrier_before_approval,
       count(*) FILTER (WHERE order_delivered_customer_date < order_delivered_carrier_date) AS delivery_before_carrier,
       count(*) FILTER (WHERE order_delivered_customer_date < order_purchase_timestamp) AS delivery_before_purchase,
       count(*) FILTER (WHERE order_estimated_delivery_date < order_purchase_timestamp::date) AS promise_before_purchase,
       count(*) FILTER (WHERE order_estimated_delivery_date IS NULL) AS missing_promise
FROM analytics.order_timeline;

SELECT count(*) AS sellers, count(*) FILTER (WHERE observed_deliveries=0) AS no_history,
       count(*) FILTER (WHERE observed_deliveries<20) AS below_20,
       percentile_disc(ARRAY[0.1,0.5,0.9]) WITHIN GROUP (ORDER BY observed_deliveries) AS sample_p10_50_90
FROM analytics.seller_samples;

-- Keep signed intervals. Negative values are evidence for the anomaly audit.
WITH times AS MATERIALIZED (SELECT * FROM staging.orders)
SELECT metric, count(duration) AS pairs,
       percentile_disc(ARRAY[0.1,0.5,0.9]) WITHIN GROUP (ORDER BY duration) AS p10_50_90
FROM times CROSS JOIN LATERAL (VALUES
    ('approval', order_approved_at - order_purchase_timestamp),
    ('handoff', order_delivered_carrier_date - order_approved_at),
    ('transit', order_delivered_customer_date - order_delivered_carrier_date),
    ('total', order_delivered_customer_date - order_purchase_timestamp),
    ('promise', order_estimated_delivery_date - order_purchase_timestamp)
) AS d(metric,duration) GROUP BY metric ORDER BY metric;

-- Complete Monday calendar so a week without orders stays visible.
WITH cohorts AS (
    SELECT date_trunc('week',order_purchase_timestamp)::date AS week,
           count(*) AS volume, count(order_delivered_customer_date) AS observed
    FROM staging.orders WHERE order_purchase_timestamp IS NOT NULL GROUP BY 1
), calendar AS (
    SELECT generate_series(min(week)::timestamp,max(week)::timestamp,'1 week')::date AS week FROM cohorts
)
SELECT week, coalesce(volume,0) AS purchases, coalesce(observed,0) AS observed,
       round(100.0*observed/volume,2) AS coverage_pct,
       round(avg(coalesce(volume,0)) OVER (ORDER BY week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW),1) AS trailing_4w
FROM calendar LEFT JOIN cohorts USING (week) ORDER BY week;
COMMIT;
