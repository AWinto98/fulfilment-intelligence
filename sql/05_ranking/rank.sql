-- Strategy versions: deadline-v1, milestone-v1.
-- Development hypotheses: 48h since approval, 72h age, 48h remaining,
-- and at least 20 observed seller deliveries. Freeze before evaluation.
-- Input: pg_temp.features, one row per (cutoff, order_id), observable at cutoff.
-- Keep every rank for capacity experiments; queue alone applies the 100 cap.
DROP VIEW IF EXISTS pg_temp.queue;
DROP TABLE IF EXISTS pg_temp.ranked;

CREATE TEMP TABLE ranked AS
WITH signals AS (
    SELECT
        f.*,
        COALESCE(
            f.approved_at IS NOT NULL
            AND f.handoff_at IS NULL
            AND f.cutoff - f.approved_at >= INTERVAL '48 hours',
            false
        ) AS dispatch_overdue,
        COALESCE(f.age_hours >= 72, false) AS aged,
        COALESCE(
            f.seller_n >= 20 AND f.seller_rate > f.market_rate,
            false
        ) AS seller_above_market,
        COALESCE(f.remaining_hours <= 48, false) AS deadline_near,
        CASE
            WHEN COALESCE(f.ambiguous, true)
                THEN 'Uncertain milestone evidence; manual review'
            WHEN f.seller_count IS NULL OR f.seller_count = 0
                THEN 'Missing seller association; manual review'
            WHEN f.seller_count > 1
                THEN 'Multiple sellers with order-level milestones; manual review'
            WHEN f.approved_at IS NULL
                THEN 'No approval recorded by cutoff; manual review'
            WHEN f.handoff_at IS NOT NULL
                THEN 'Recorded carrier handoff; carrier follow-up'
            ELSE 'Approved with no recorded carrier handoff; seller follow-up'
        END AS action_text
    FROM pg_temp.features AS f
), scored AS (
    SELECT
        s.*,
        (CASE WHEN s.dispatch_overdue THEN 2 ELSE 0 END
         + CASE WHEN s.aged THEN 1 ELSE 0 END
         + CASE WHEN s.seller_above_market THEN 1 ELSE 0 END
         + CASE WHEN s.deadline_near THEN 1 ELSE 0 END)::integer AS points
    FROM signals AS s
), explained AS (
    SELECT
        s.*,
        CASE WHEN s.points = 0 THEN 'No milestone points; ordered by deadline and order ID'
        ELSE concat_ws('; ',
            CASE WHEN s.dispatch_overdue
                THEN '2 points: approved at least 48 hours ago with no recorded handoff' END,
            CASE WHEN s.aged THEN '1 point: order age at least 72 hours' END,
            CASE WHEN s.seller_above_market
                THEN '1 point: seller late share exceeds observable marketplace rate (at least 20 deliveries)' END,
            CASE WHEN s.deadline_near THEN '1 point: at most 48 hours to deadline' END
        ) END AS points_reason
    FROM scored AS s
)
SELECT
    e.cutoff,
    e.order_id,
    'deadline'::text AS strategy,
    row_number() OVER (
        PARTITION BY e.cutoff ORDER BY e.deadline, e.order_id COLLATE "C"
    ) AS rank,
    0::integer AS score,
    ('Earliest promised delivery deadline, then order ID; ' || e.action_text)::text AS reason,
    e.action_text::text AS action
FROM explained AS e
UNION ALL
SELECT
    e.cutoff,
    e.order_id,
    'milestone'::text AS strategy,
    row_number() OVER (
        PARTITION BY e.cutoff
        ORDER BY e.points DESC, e.deadline, e.order_id COLLATE "C"
    ) AS rank,
    e.points AS score,
    (e.points_reason || '; ' || e.action_text)::text AS reason,
    e.action_text::text AS action
FROM explained AS e;

CREATE TEMP VIEW queue AS
SELECT * FROM pg_temp.ranked WHERE rank <= 100;
