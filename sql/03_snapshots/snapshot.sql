-- A promise covers the entire calendar day. Delivery at cutoff closes the order.
CREATE TEMP TABLE snapshots AS
SELECT m.cutoff, t.order_id, t.order_purchase_timestamp AS purchased_at,
       t.order_estimated_delivery_date::date + interval '1 day' AS deadline,
       CASE WHEN t.order_approved_at <= m.cutoff THEN t.order_approved_at END AS approved_at,
       CASE WHEN t.order_delivered_carrier_date <= m.cutoff THEN t.order_delivered_carrier_date END AS handoff_at,
       t.seller_count
FROM mornings m JOIN timeline t
  ON t.order_purchase_timestamp <= m.cutoff
 AND t.order_estimated_delivery_date::date >= m.cutoff::date
 AND (t.order_delivered_customer_date IS NULL OR t.order_delivered_customer_date > m.cutoff);
ALTER TABLE snapshots ADD PRIMARY KEY (cutoff,order_id);
ANALYZE snapshots;
