\set ON_ERROR_STOP on
BEGIN;
LOCK TABLE raw.orders, raw.order_items, raw.sellers, raw.load_manifest IN SHARE MODE;
SELECT (SELECT count(*) FROM raw.orders) AS orders,
       (SELECT count(*) FROM raw.order_items) AS items,
       (SELECT count(*) FROM raw.sellers) AS sellers;
\ir 01_typed.sql
\ir 02_orders.sql
\ir ../../tests/sql/02_grain.sql
COMMIT;
