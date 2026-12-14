-- Synthetic, rollback-only phase 03 checks; requires the phase 02 relations.
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE timeline (LIKE analytics.order_timeline);
CREATE TEMP TABLE links (order_id text, seller_id text);
CREATE TEMP TABLE mornings (cutoff timestamp, period text);
CREATE TEMP TABLE config (observation_end timestamp);
INSERT INTO config VALUES ('2017-03-01');
INSERT INTO mornings VALUES
 ('2017-01-01 09:00', 'development'),
 ('2017-01-02 09:00', 'development'),
 ('2017-01-04 09:00', 'development'),
 ('2017-01-06 09:00', 'development'),
 ('2017-02-01 09:00', 'development');

-- Disjoint capacity cohorts: deliveries clear each cohort before the next cutoff.
INSERT INTO timeline
 (order_id, order_status, order_purchase_timestamp, order_approved_at,
  order_delivered_customer_date, order_estimated_delivery_date, seller_count)
SELECT 'capacity_' || to_char(d, 'DD') || '_' || lpad(i::text, 3, '0'),
       'delivered', d, d, d + interval '1 day 12 hours', d + interval '3 days', 1
FROM (VALUES (timestamp '2017-01-02', 99),
             (timestamp '2017-01-04', 100),
             (timestamp '2017-01-06', 101)) AS cohorts(d, n)
CROSS JOIN LATERAL generate_series(1, n) AS numbers(i);
INSERT INTO links SELECT order_id, 'cohort_seller' FROM timeline;

-- 20/20 late, 0/20 late and 19/19 late sellers. The third must fall back
-- to the marketplace rate despite its apparently perfect late share.
INSERT INTO timeline
 (order_id, order_status, order_purchase_timestamp, order_approved_at,
  order_delivered_carrier_date, order_delivered_customer_date,
  order_estimated_delivery_date, seller_count)
SELECT seller || '_history_' || i, 'delivered', '2017-01-18', '2017-01-18',
       '2017-01-19',
       CASE WHEN seller = 'good' THEN timestamp '2017-01-20 12:00'
            ELSE timestamp '2017-01-21 01:00' END,
       '2017-01-20', 1
FROM (VALUES ('late', 20), ('good', 20), ('sparse', 19)) AS sellers(seller, n)
CROSS JOIN LATERAL generate_series(1, n) AS numbers(i);
INSERT INTO links
SELECT order_id, split_part(order_id, '_history_', 1)
FROM timeline WHERE order_id LIKE '%_history_%';

INSERT INTO timeline
 (order_id, order_status, order_purchase_timestamp, order_approved_at,
  order_delivered_carrier_date, order_delivered_customer_date,
  order_estimated_delivery_date, seller_count)
VALUES
 -- Events equal to cutoff are visible; purchase equal to cutoff is eligible.
 ('equal_events', 'delivered', '2017-02-01 09:00', '2017-02-01 09:00',
  '2017-02-01 09:00', '2017-02-03', '2017-02-02', 1),
 ('delivered_equal', 'delivered', '2017-01-28', '2017-01-28',
  '2017-01-29', '2017-02-01 09:00', '2017-02-02', 1),
 ('future_purchase', 'created', '2017-02-01 09:00:01', NULL,
  NULL, NULL, '2017-02-02', 1),
 ('expired_deadline', 'created', '2017-01-28', NULL,
  NULL, NULL, '2017-01-31', 1),
 ('missing_deadline', 'created', '2017-01-28', NULL,
  NULL, NULL, NULL, 1),
 -- The final status must not remove a candidate without an observed delivery.
 ('future_approval', 'canceled', '2017-01-31', '2017-02-02',
  NULL, NULL, '2017-02-02', 1),
 ('future_handoff', 'shipped', '2017-01-29 09:00', '2017-01-30 09:00',
  '2017-02-02', NULL, '2017-02-02', 1),
 -- Exact inclusive rule boundaries and their one-second-younger controls.
 ('threshold_equal', 'approved', '2017-01-29 09:00', '2017-01-30 09:00',
  NULL, NULL, '2017-02-02', 1),
 ('threshold_below', 'approved', '2017-01-29 09:00:01', '2017-01-30 09:00:01',
  NULL, NULL, '2017-02-03', 1),
 ('supported_seller', 'created', '2017-02-01', NULL,
  NULL, NULL, '2017-02-05', 1),
 ('sparse_seller', 'created', '2017-02-01', NULL,
  NULL, NULL, '2017-02-05', 1),
 ('multiple_sellers', 'approved', '2017-01-31', '2017-01-31',
  NULL, NULL, '2017-02-05', 2),
 ('missing_seller', 'created', '2017-02-01', NULL,
  NULL, NULL, '2017-02-05', 0),
 ('handoff_without_approval', 'shipped', '2017-01-31', NULL,
  '2017-02-01 00:00', NULL, '2017-02-05', 1);
INSERT INTO links
SELECT order_id,
       CASE order_id WHEN 'supported_seller' THEN 'late'
                     WHEN 'sparse_seller' THEN 'sparse'
                     WHEN 'multiple_sellers' THEN 'late'
                     ELSE 'new_seller' END
FROM timeline
WHERE order_id NOT LIKE 'capacity_%' AND order_id NOT LIKE '%_history_%'
  AND order_id <> 'missing_seller';
INSERT INTO links VALUES ('multiple_sellers', 'good');

\ir ../../sql/03_snapshots/snapshot.sql
\ir ../../sql/04_features/features.sql
\ir ../../sql/05_ranking/rank.sql

DO $$
DECLARE
    d timestamp;
    n integer;
    s text;
BEGIN
    -- Check each strategy separately, including a morning with no candidates.
    FOR d, n IN SELECT * FROM (VALUES
        (timestamp '2017-01-01 09:00', 0),
        (timestamp '2017-01-02 09:00', 99),
        (timestamp '2017-01-04 09:00', 100),
        (timestamp '2017-01-06 09:00', 101)) AS expected(cutoff, n)
    LOOP
        FOREACH s IN ARRAY ARRAY['deadline', 'milestone'] LOOP
            IF (SELECT count(*) FROM ranked WHERE cutoff = d AND strategy = s) <> n
               OR (SELECT count(*) FROM queue WHERE cutoff = d AND strategy = s) <> least(n, 100)
            THEN RAISE EXCEPTION 'Capacity mismatch: cutoff %, strategy %, expected %', d, s, n;
            END IF;
        END LOOP;
    END LOOP;
    IF EXISTS (SELECT FROM ranked GROUP BY cutoff, strategy, order_id HAVING count(*) <> 1)
       OR EXISTS (SELECT FROM features GROUP BY cutoff, order_id HAVING count(*) <> 1)
       OR EXISTS (SELECT FROM queue WHERE rank > 100)
       OR EXISTS (SELECT FROM ranked WHERE strategy NOT IN ('deadline', 'milestone'))
    THEN RAISE EXCEPTION 'Invalid grain, strategy or capacity'; END IF;

    -- Every cohort ties on deadline and score. Both use ascending text ID.
    IF EXISTS (
        SELECT FROM ranked
        WHERE cutoff IN (timestamp '2017-01-02 09:00', timestamp '2017-01-04 09:00',
                         timestamp '2017-01-06 09:00')
          AND rank <> right(order_id, 3)::bigint
    ) OR EXISTS (SELECT FROM queue WHERE order_id = 'capacity_06_101')
    THEN RAISE EXCEPTION 'Tie ordering or 101st-order exclusion failed'; END IF;

    IF NOT EXISTS (SELECT FROM features WHERE order_id = 'equal_events'
        AND cutoff = '2017-02-01 09:00' AND age_hours = 0
        AND approved_at = cutoff AND handoff_at = cutoff)
       OR EXISTS (SELECT FROM features WHERE order_id IN
           ('delivered_equal', 'future_purchase', 'expired_deadline', 'missing_deadline'))
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'future_approval'
           AND approved_at IS NULL AND handoff_at IS NULL)
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'future_handoff'
           AND handoff_at IS NULL AND approved_at = '2017-01-30 09:00')
    THEN RAISE EXCEPTION 'Cutoff equality, eligibility or event masking failed'; END IF;

    IF NOT EXISTS (SELECT FROM features WHERE order_id = 'threshold_equal'
        AND age_hours = 72 AND remaining_hours = 39
        AND deadline = '2017-02-03 00:00')
       OR NOT EXISTS (SELECT FROM ranked WHERE order_id = 'threshold_equal'
           AND strategy = 'milestone' AND score = 4)
       OR NOT EXISTS (SELECT FROM ranked WHERE order_id = 'threshold_below'
           AND strategy = 'milestone' AND score = 0)
    THEN RAISE EXCEPTION 'Inclusive milestone thresholds or exclusive deadline failed'; END IF;

    IF EXISTS (SELECT FROM features WHERE cutoff = '2017-01-02 09:00'
        AND (seller_rate IS DISTINCT FROM 0 OR market_rate IS DISTINCT FROM 0
             OR seller_n IS DISTINCT FROM 0))
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'supported_seller'
           AND seller_id = 'late' AND seller_n = 20 AND seller_rate = 1
           AND market_rate = 39::numeric / 360)
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'sparse_seller'
           AND seller_n = 19 AND seller_rate = market_rate)
       OR NOT EXISTS (SELECT FROM ranked WHERE order_id = 'supported_seller'
           AND strategy = 'milestone' AND score = 1)
       OR NOT EXISTS (SELECT FROM ranked WHERE order_id = 'sparse_seller'
           AND strategy = 'milestone' AND score = 0)
    THEN RAISE EXCEPTION 'Observable seller samples, cold start or sparse fallback failed'; END IF;

    IF NOT EXISTS (SELECT FROM features WHERE order_id = 'multiple_sellers'
        AND seller_count = 2 AND seller_id = 'late'
        AND seller_rate = 1 AND seller_n = 20)
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'missing_seller'
           AND seller_count = 0)
       OR NOT EXISTS (SELECT FROM features WHERE order_id = 'handoff_without_approval'
           AND ambiguous)
       OR EXISTS (SELECT FROM ranked WHERE order_id IN ('multiple_sellers', 'missing_seller', 'handoff_without_approval')
           AND action NOT ILIKE '%manual%')
       OR EXISTS (SELECT FROM ranked WHERE order_id = 'equal_events'
           AND action NOT ILIKE '%carrier%')
       OR EXISTS (SELECT FROM ranked WHERE order_id = 'future_handoff'
           AND action NOT ILIKE '%seller%')
       OR EXISTS (SELECT FROM ranked WHERE nullif(trim(reason), '') IS NULL
           OR nullif(trim(action), '') IS NULL)
    THEN RAISE EXCEPTION 'Seller grain, supporting seller or operational action failed'; END IF;
END $$;
ROLLBACK;
