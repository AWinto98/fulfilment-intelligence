-- Use receipt evidence by the label window end. Do not backdate future
-- contradictions or undated terminal status into development labels.
CREATE TEMP VIEW labels AS
WITH events AS (
 SELECT order_id,order_delivered_customer_date AS received_at,
        order_delivered_carrier_date AS handoff_at,order_status,
        CASE WHEN order_delivered_customer_date < '2018-01-01' THEN timestamp '2018-01-01'
             WHEN order_delivered_customer_date < '2018-04-02' THEN timestamp '2018-04-02'
             ELSE timestamp '2018-11-01' END AS boundary
 FROM staging.orders
 WHERE order_delivered_customer_date >= order_purchase_timestamp
   AND order_delivered_customer_date < '2018-11-01'
)
SELECT order_id, received_at FROM events
WHERE (handoff_at IS NULL OR handoff_at <= received_at OR handoff_at >= boundary)
  AND (boundary < '2018-11-01' OR order_status NOT IN ('canceled','unavailable'));
