\set ON_ERROR_STOP on

-- Read-only checks: run after the staging and analytics definitions on either
-- real data or synthetic data. Set -v fixture=1 for the named fixture checks.
DO $$
BEGIN
    IF (SELECT count(*) FROM raw.orders) <> (SELECT count(*) FROM staging.orders)
       OR (SELECT count(*) FROM raw.order_items) <> (SELECT count(*) FROM staging.items)
       OR (SELECT count(*) FROM raw.sellers) <> (SELECT count(*) FROM staging.sellers)
    THEN RAISE EXCEPTION 'staging lost source rows';
    END IF;
    IF EXISTS (SELECT order_id FROM staging.orders GROUP BY order_id HAVING count(*) <> 1)
       OR EXISTS (SELECT 1 FROM staging.orders WHERE order_id IS NULL)
       OR EXISTS (SELECT order_id, order_item_id FROM staging.items
                  GROUP BY order_id, order_item_id HAVING count(*) <> 1)
       OR EXISTS (SELECT 1 FROM staging.items WHERE order_id IS NULL OR order_item_id IS NULL)
       OR EXISTS (SELECT seller_id FROM staging.sellers GROUP BY seller_id HAVING count(*) <> 1)
       OR EXISTS (SELECT 1 FROM staging.sellers WHERE seller_id IS NULL) THEN
        RAISE EXCEPTION 'staging primary-key grain violated';
    END IF;

    IF EXISTS (SELECT order_id FROM analytics.order_timeline
               GROUP BY order_id HAVING count(*) <> 1)
       OR EXISTS (SELECT 1 FROM analytics.order_timeline WHERE order_id IS NULL)
       OR EXISTS (
           (SELECT order_id FROM staging.orders
            EXCEPT SELECT order_id FROM analytics.order_timeline)
           UNION ALL
           (SELECT order_id FROM analytics.order_timeline
            EXCEPT SELECT order_id FROM staging.orders)
       ) THEN
        RAISE EXCEPTION 'timeline must contain exactly one row per staging order';
    END IF;

    -- Compare every group, including items whose order is absent from orders.
    -- EXCEPT ALL also exposes duplicated summaries and bridge links.
    IF EXISTS (
        WITH expected AS (
            SELECT order_id, count(*) AS item_count, CASE WHEN count(price) = count(*) THEN sum(price) END AS item_value,
                   CASE WHEN count(freight_value) = count(*) THEN sum(freight_value) END AS freight_value,
                   count(DISTINCT seller_id) FILTER (WHERE seller_id ~ '[^[:space:]]') AS seller_count
            FROM staging.items
            GROUP BY order_id
        )
        (SELECT order_id, item_count, item_value, freight_value, seller_count FROM expected
         EXCEPT ALL
         SELECT order_id, item_count, item_value, freight_value, seller_count
         FROM analytics.order_items_summary)
        UNION ALL
        (SELECT order_id, item_count, item_value, freight_value, seller_count
         FROM analytics.order_items_summary
         EXCEPT ALL
         SELECT order_id, item_count, item_value, freight_value, seller_count FROM expected)
    ) THEN
        RAISE EXCEPTION 'item summary does not reconcile with all staged items, including orphans';
    END IF;

    IF EXISTS (
        (SELECT DISTINCT order_id, seller_id FROM staging.items
         WHERE seller_id ~ '[^[:space:]]'
         EXCEPT ALL SELECT order_id, seller_id FROM analytics.order_sellers)
        UNION ALL
        (SELECT order_id, seller_id FROM analytics.order_sellers
         EXCEPT ALL SELECT DISTINCT order_id, seller_id FROM staging.items
         WHERE seller_id ~ '[^[:space:]]')
    ) THEN
        RAISE EXCEPTION 'order seller bridge must contain each distinct item seller link once';
    END IF;

    -- Compare timeline fields with their validated source relations.
    IF (
        SELECT count(*) FROM staging.orders o JOIN analytics.order_timeline t USING (order_id)
        LEFT JOIN analytics.order_items_summary i USING (order_id)
        WHERE ROW(t.*) IS DISTINCT FROM
              ROW(o.*, coalesce(i.item_count,0), i.item_value, i.freight_value, coalesce(i.seller_count,0))
    ) > 0 THEN
        RAISE EXCEPTION 'timeline changed source fields or miscounted order items';
    END IF;

    -- Partition the source independently: order totals plus orphan totals must
    -- conserve every item and both amounts. A missing component makes its total unknown.
    IF EXISTS (
        WITH partitioned AS (
            SELECT t.item_count, t.item_value, t.freight_value
            FROM analytics.order_timeline AS t
            UNION ALL
            SELECT count(*),
                   CASE WHEN count(i.price) = count(*) THEN sum(i.price) END,
                   CASE WHEN count(i.freight_value) = count(*) THEN sum(i.freight_value) END
            FROM staging.items AS i
            WHERE NOT EXISTS (SELECT 1 FROM staging.orders AS o WHERE o.order_id = i.order_id)
        )
        SELECT 1
        WHERE (SELECT ROW(coalesce(sum(item_count), 0),
                          CASE WHEN count(*) FILTER (WHERE item_count > 0 AND item_value IS NULL) = 0
                               THEN sum(item_value) END,
                          CASE WHEN count(*) FILTER (WHERE item_count > 0 AND freight_value IS NULL) = 0
                               THEN sum(freight_value) END)
               FROM partitioned)
              IS DISTINCT FROM
              (SELECT ROW(count(*)::numeric,
                          CASE WHEN count(price) = count(*) THEN sum(price) END,
                          CASE WHEN count(freight_value) = count(*) THEN sum(freight_value) END) FROM staging.items)
    ) THEN
        RAISE EXCEPTION 'timeline plus orphan items does not conserve source totals';
    END IF;
END
$$;

\if :{?fixture}
DO $$
BEGIN
    IF (SELECT count(*) FROM analytics.order_timeline WHERE order_id = 'order_multi') <> 1
       OR NOT EXISTS (
           SELECT 1 FROM analytics.order_timeline
           WHERE order_id = 'order_multi'
             AND item_count = 3 AND seller_count = 2
             AND item_value = 225.00 AND freight_value = 22.50
       )
       OR (SELECT count(*) FROM analytics.order_sellers WHERE order_id = 'order_multi') <> 2
       OR NOT EXISTS (SELECT 1 FROM analytics.order_sellers
                      WHERE order_id = 'order_multi' AND seller_id = 'seller_a')
       OR NOT EXISTS (SELECT 1 FROM analytics.order_sellers
                      WHERE order_id = 'order_multi' AND seller_id = 'seller_b') THEN
        RAISE EXCEPTION 'order_multi must retain three items, two sellers and one order total';
    END IF;
END
$$;
\endif
