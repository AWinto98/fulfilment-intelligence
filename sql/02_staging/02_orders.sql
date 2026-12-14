-- Aggregate before joining so a second seller cannot multiply order totals.
CREATE OR REPLACE VIEW analytics.order_items_summary AS
SELECT order_id, count(*) AS item_count,
       CASE WHEN count(price) = count(*) THEN sum(price) END AS item_value,
       CASE WHEN count(freight_value) = count(*) THEN sum(freight_value) END AS freight_value,
       count(DISTINCT seller_id) FILTER (WHERE seller_id ~ '[^[:space:]]') AS seller_count
FROM staging.items
GROUP BY order_id;

CREATE OR REPLACE VIEW analytics.order_sellers AS
SELECT DISTINCT order_id, seller_id
FROM staging.items
WHERE seller_id ~ '[^[:space:]]';

-- Internal retrospective relation. Never feed unmasked events to a predictor.
CREATE OR REPLACE VIEW analytics.order_timeline AS
SELECT o.*, coalesce(i.item_count, 0) AS item_count,
       i.item_value, i.freight_value, coalesce(i.seller_count, 0) AS seller_count
FROM staging.orders o
LEFT JOIN analytics.order_items_summary i USING (order_id);

CREATE OR REPLACE VIEW analytics.seller_samples AS
SELECT s.seller_id, count(o.order_id) AS orders,
       count(o.order_delivered_customer_date) AS observed_deliveries
FROM staging.sellers s
LEFT JOIN analytics.order_sellers b USING (seller_id)
LEFT JOIN staging.orders o ON o.order_id = b.order_id
GROUP BY s.seller_id;
