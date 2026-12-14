-- The source records wall time to whole seconds. Preserve it without a timezone.
CREATE OR REPLACE FUNCTION staging.parse_timestamp(value text)
RETURNS timestamp without time zone
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT CASE
        WHEN value ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2} ([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$'
         AND pg_input_is_valid(value, 'timestamp without time zone')
        THEN value::timestamp without time zone
    END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_amount(value text)
RETURNS numeric
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT CASE
        WHEN value ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$'
         AND pg_input_is_valid(value, 'numeric')
        THEN value::numeric
    END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_order_item_id(value text)
RETURNS integer
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT CASE
        WHEN value ~ '^[0-9]+$' AND pg_input_is_valid(value, 'integer')
        THEN NULLIF(value::integer, 0)
    END;
$$;

CREATE OR REPLACE VIEW staging.orders AS
SELECT order_id,
       customer_id,
       order_status,
       staging.parse_timestamp(order_purchase_timestamp) AS order_purchase_timestamp,
       staging.parse_timestamp(order_approved_at) AS order_approved_at,
       staging.parse_timestamp(order_delivered_carrier_date) AS order_delivered_carrier_date,
       staging.parse_timestamp(order_delivered_customer_date) AS order_delivered_customer_date,
       staging.parse_timestamp(order_estimated_delivery_date) AS order_estimated_delivery_date
FROM raw.orders
WHERE order_id ~ '[^[:space:]]';

CREATE OR REPLACE VIEW staging.items AS
SELECT item.order_id,
       parsed.order_item_id,
       item.product_id,
       item.seller_id,
       staging.parse_timestamp(item.shipping_limit_date) AS shipping_limit_date,
       staging.parse_amount(item.price) AS price,
       staging.parse_amount(item.freight_value) AS freight_value
FROM raw.order_items AS item
CROSS JOIN LATERAL (
    SELECT staging.parse_order_item_id(item.order_item_id) AS order_item_id
) AS parsed
WHERE item.order_id ~ '[^[:space:]]' AND parsed.order_item_id IS NOT NULL;

CREATE OR REPLACE VIEW staging.sellers AS
SELECT seller_id, seller_zip_code_prefix, seller_city, seller_state
FROM raw.sellers
WHERE seller_id ~ '[^[:space:]]';

CREATE OR REPLACE FUNCTION staging.assert_keys() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM raw.orders WHERE COALESCE(order_id, '') !~ '[^[:space:]]') THEN
        RAISE EXCEPTION 'Missing primary key in raw.orders (order_id)';
    END IF;
    IF EXISTS (
        SELECT 1 FROM raw.order_items
        WHERE COALESCE(order_id, '') !~ '[^[:space:]]'
           OR staging.parse_order_item_id(order_item_id) IS NULL
    ) THEN
        RAISE EXCEPTION 'Missing or invalid primary key in raw.order_items (order_id, order_item_id)';
    END IF;
    IF EXISTS (SELECT 1 FROM raw.sellers WHERE COALESCE(seller_id, '') !~ '[^[:space:]]') THEN
        RAISE EXCEPTION 'Missing primary key in raw.sellers (seller_id)';
    END IF;
    IF EXISTS (SELECT 1 FROM staging.orders GROUP BY order_id HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'Duplicate primary key in raw.orders (order_id)';
    END IF;
    IF EXISTS (SELECT 1 FROM staging.items GROUP BY order_id, order_item_id HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'Duplicate primary key in raw.order_items (order_id, order_item_id)';
    END IF;
    IF EXISTS (SELECT 1 FROM staging.sellers GROUP BY seller_id HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'Duplicate primary key in raw.sellers (seller_id)';
    END IF;
END
$$;

SELECT staging.assert_keys();

CREATE OR REPLACE VIEW staging.issues AS
SELECT source_table,
       source_key,
       field,
       CASE WHEN field_value ~ '[^[:space:]]' THEN 'invalid' ELSE 'missing' END AS reason
FROM (
    SELECT 'orders'::text AS source_table, orders.order_id AS source_key,
           fields.field, fields.field_value
    FROM raw.orders AS orders
    CROSS JOIN LATERAL (VALUES
        ('order_purchase_timestamp', order_purchase_timestamp, staging.parse_timestamp(order_purchase_timestamp) IS NULL),
        ('order_approved_at', order_approved_at, staging.parse_timestamp(order_approved_at) IS NULL),
        ('order_delivered_carrier_date', order_delivered_carrier_date, staging.parse_timestamp(order_delivered_carrier_date) IS NULL),
        ('order_delivered_customer_date', order_delivered_customer_date, staging.parse_timestamp(order_delivered_customer_date) IS NULL),
        ('order_estimated_delivery_date', order_estimated_delivery_date, staging.parse_timestamp(order_estimated_delivery_date) IS NULL)
    ) AS fields(field, field_value, parsed_is_null)
    WHERE fields.parsed_is_null

    UNION ALL

    SELECT 'order_items'::text, item.order_id || ':' || item.order_item_id,
           fields.field, fields.field_value
    FROM raw.order_items AS item
    CROSS JOIN LATERAL (VALUES
        ('shipping_limit_date', shipping_limit_date, staging.parse_timestamp(shipping_limit_date) IS NULL),
        ('price', price, staging.parse_amount(price) IS NULL),
        ('freight_value', freight_value, staging.parse_amount(freight_value) IS NULL)
    ) AS fields(field, field_value, parsed_is_null)
    WHERE fields.parsed_is_null
) AS invalid_fields;
