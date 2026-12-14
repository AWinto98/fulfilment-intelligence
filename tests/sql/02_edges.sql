-- Run only in the synthetic database. Leave the original fixtures untouched.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF right(current_database(),5) <> '_test' OR
       NOT EXISTS (SELECT FROM raw.orders WHERE order_id='order_multi') THEN
        RAISE EXCEPTION 'Expected synthetic test database';
    END IF;
END $$;
INSERT INTO raw.sellers (seller_id) VALUES ('cold_start');
INSERT INTO raw.order_items (order_id,order_item_id,seller_id,price,freight_value)
VALUES ('absent_order','1','absent_seller','12.34','1.05');
UPDATE raw.orders SET order_delivered_customer_date='2017-02-30 10:30:00'
WHERE order_id='order_multi';
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM staging.issues WHERE source_key='order_multi'
                   AND field='order_delivered_customer_date' AND reason='invalid')
       OR NOT EXISTS (SELECT FROM analytics.order_timeline WHERE order_id='order_multi'
                      AND order_delivered_customer_date IS NULL AND item_count=3)
       OR NOT EXISTS (SELECT FROM analytics.seller_samples WHERE seller_id='cold_start'
                      AND orders=0 AND observed_deliveries=0)
       OR NOT EXISTS (SELECT FROM analytics.order_items_summary WHERE order_id='absent_order'
                      AND item_value=12.34)
    THEN RAISE EXCEPTION 'Invalid date, cold seller or orphan reconciliation failed';
    END IF;
END $$;
\ir 02_grain.sql
ROLLBACK;
