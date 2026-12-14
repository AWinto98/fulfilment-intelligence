-- Each valid receipt adds one market observation and one per linked seller.
-- No final statuses. A current candidate cannot have a receipt by its cutoff.
CREATE TEMP TABLE receipts AS
SELECT order_id, order_delivered_customer_date AS observed_at,
       (order_delivered_customer_date >= order_estimated_delivery_date::date + interval '1 day')::int AS late
FROM timeline
WHERE order_delivered_customer_date >= order_purchase_timestamp
  AND order_estimated_delivery_date IS NOT NULL;
-- A future handoff must not alter what was known at the time of receipt.
CREATE TEMP TABLE history AS
WITH events AS (
    SELECT NULL::text AS seller_id, observed_at, late FROM receipts
    UNION ALL
    SELECT l.seller_id, r.observed_at, r.late FROM receipts r JOIN links l USING(order_id)
)
SELECT seller_id, observed_at, count(*) OVER w AS n,
       sum(late) OVER w / (count(*) OVER w)::numeric AS rate
FROM events WINDOW w AS (PARTITION BY seller_id ORDER BY observed_at
                         RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW);
CREATE INDEX ON history (seller_id, observed_at DESC);
ANALYZE history;
CREATE TEMP TABLE market AS
SELECT cutoff, coalesce((SELECT rate FROM history WHERE seller_id IS NULL
                          AND observed_at <= cutoff ORDER BY observed_at DESC LIMIT 1),0) AS market_rate
FROM mornings;

-- Compute history just once per active seller and morning.
CREATE TEMP TABLE support AS
SELECT a.*, coalesce(h.n,0) AS n, h.rate
FROM (SELECT DISTINCT cutoff, seller_id FROM snapshots JOIN links USING(order_id)) a
LEFT JOIN LATERAL (
    SELECT n, rate FROM history
    WHERE seller_id=a.seller_id AND observed_at <= a.cutoff ORDER BY observed_at DESC LIMIT 1
) h ON true;
ANALYZE support;

CREATE TEMP TABLE features AS
WITH chosen AS (
    SELECT DISTINCT ON (s.cutoff,l.order_id) s.cutoff, l.order_id, s.seller_id, n, rate
    FROM links l JOIN snapshots x USING(order_id)
    JOIN support s ON s.cutoff=x.cutoff AND s.seller_id=l.seller_id
    ORDER BY s.cutoff,l.order_id, CASE WHEN n>=20 THEN rate END DESC NULLS LAST,
             n DESC,s.seller_id
)
SELECT x.cutoff,x.order_id,x.deadline,
       extract(epoch FROM x.cutoff-purchased_at)/3600 AS age_hours,
       extract(epoch FROM x.deadline-x.cutoff)/3600 AS remaining_hours,
       approved_at,handoff_at,
       CASE WHEN handoff_at IS NOT NULL THEN 'Carrier handoff'
            WHEN approved_at IS NOT NULL THEN 'Approved' ELSE 'Purchased' END AS milestone,
       coalesce(approved_at < purchased_at,false) OR
       (handoff_at IS NOT NULL AND (approved_at IS NULL OR handoff_at < approved_at)) AS ambiguous,
       seller_count, CASE WHEN n>=20 THEN rate ELSE market_rate END AS seller_rate,
       market_rate,coalesce(n,0) AS seller_n,c.seller_id
FROM snapshots x JOIN market USING(cutoff) LEFT JOIN chosen c USING(cutoff,order_id);
ALTER TABLE features ADD PRIMARY KEY (cutoff,order_id);
ANALYZE features;
