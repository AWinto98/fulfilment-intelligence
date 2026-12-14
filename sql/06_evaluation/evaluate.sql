-- Run after ranking. Final outcomes are retrospective and never enter a queue.
-- Final statuses lack transition times. They are retrospective evidence only.
CREATE TEMP TABLE evaluation_slots ON COMMIT DROP AS
SELECT m.period, q.cutoff, q.strategy, q.rank, q.order_id, f.deadline,
       q.reason, q.action,
       CASE
           WHEN t.order_delivered_customer_date <= c.observation_end THEN
               CASE
                   WHEN t.order_delivered_customer_date < t.order_purchase_timestamp
                       OR (t.order_delivered_carrier_date <= c.observation_end
                           AND t.order_delivered_customer_date < t.order_delivered_carrier_date)
                       OR t.order_status IN ('canceled', 'unavailable')
                       THEN 'contradictory'
                   WHEN t.order_delivered_customer_date >= f.deadline THEN 'confirmed_late'
                   ELSE 'confirmed_on_time'
               END
           WHEN t.order_status = 'canceled' THEN 'cancelled'
           WHEN t.order_status = 'unavailable' THEN 'unavailable'
           WHEN t.order_status = 'delivered' AND t.order_delivered_customer_date IS NULL
               THEN 'delivered_without_timestamp'
           WHEN t.order_delivered_customer_date > c.observation_end
               OR f.deadline > c.observation_end THEN 'censored'
           ELSE 'missing_outcome'
       END AS outcome
FROM pg_temp.queue q
JOIN pg_temp.mornings m USING (cutoff)
JOIN pg_temp.features f USING (cutoff, order_id)
LEFT JOIN pg_temp.timeline t USING (order_id)
CROSS JOIN pg_temp.config c
WHERE q.rank <= 100;

CREATE UNIQUE INDEX ON evaluation_slots (cutoff, order_id, strategy);
ANALYZE pg_temp.evaluation_slots;

-- Reset first alerts at each comparison period boundary.
CREATE TEMP TABLE evaluation_first_late ON COMMIT DROP AS
SELECT period, strategy, order_id, deadline, min(cutoff) AS first_alert,
       extract(epoch FROM (deadline - min(cutoff))) / 3600 AS lead_hours
FROM pg_temp.evaluation_slots
WHERE outcome = 'confirmed_late'
GROUP BY period, strategy, order_id, deadline;

CREATE TEMP TABLE metrics ON COMMIT DROP AS
WITH opportunities AS (
    SELECT period, count(*) AS days
    FROM pg_temp.mornings
    GROUP BY period
), slots AS (
    SELECT period, strategy, count(*) AS used_slots,
           count(*) - count(DISTINCT order_id) AS repeat_slots,
           count(*) FILTER (WHERE outcome IN ('confirmed_late', 'confirmed_on_time'))
               AS known_outcome_slots,
           count(*) FILTER (WHERE outcome = 'confirmed_late') AS confirmed_late_slots
    FROM pg_temp.evaluation_slots
    GROUP BY period, strategy
), first_alerts AS (
    SELECT period, strategy, count(*) AS unique_confirmed_late_orders,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY lead_hours) AS median_first_alert_hours
    FROM pg_temp.evaluation_first_late
    GROUP BY period, strategy
)
SELECT o.period, s.strategy, o.days, o.days * 100 AS capacity_slots,
       coalesce(slots.used_slots, 0) AS used_slots,
       o.days * 100 - coalesce(slots.used_slots, 0) AS unused_slots,
       coalesce(slots.repeat_slots, 0) AS repeat_slots,
       coalesce(slots.known_outcome_slots, 0) AS known_outcome_slots,
       slots.known_outcome_slots::numeric / nullif(slots.used_slots, 0) AS known_outcome_coverage,
       coalesce(slots.confirmed_late_slots, 0) AS confirmed_late_slots,
       slots.confirmed_late_slots::numeric / nullif(slots.used_slots, 0) AS confirmed_late_slot_share,
       coalesce(a.unique_confirmed_late_orders, 0) AS unique_confirmed_late_orders,
       a.median_first_alert_hours
FROM opportunities o
CROSS JOIN (SELECT 'deadline' AS strategy UNION SELECT 'milestone'
            UNION SELECT strategy FROM evaluation_slots) s
LEFT JOIN slots ON slots.period = o.period AND slots.strategy = s.strategy
LEFT JOIN first_alerts a ON a.period = o.period AND a.strategy = s.strategy;

CREATE TEMP TABLE outcome_counts ON COMMIT DROP AS
WITH counts AS (
    SELECT period, strategy, outcome, count(*) AS slots, count(DISTINCT order_id) AS unique_orders
    FROM pg_temp.evaluation_slots
    GROUP BY period, strategy, outcome
)
SELECT m.period, m.strategy, o.outcome, coalesce(c.slots, 0) AS slots,
       coalesce(c.unique_orders, 0) AS unique_orders
FROM pg_temp.metrics m
CROSS JOIN (
    VALUES ('confirmed_late'), ('confirmed_on_time'), ('cancelled'), ('unavailable'),
           ('censored'), ('delivered_without_timestamp'), ('missing_outcome'), ('contradictory')
) o(outcome)
LEFT JOIN counts c ON c.period = m.period AND c.strategy = m.strategy AND c.outcome = o.outcome;

CREATE TEMP TABLE paired ON COMMIT DROP AS
SELECT b.period, b.order_id, b.deadline,
       b.first_alert AS deadline_first_alert, m.first_alert AS milestone_first_alert,
       b.lead_hours AS deadline_lead_hours, m.lead_hours AS milestone_lead_hours,
       m.lead_hours - b.lead_hours AS lead_gain_hours
FROM pg_temp.evaluation_first_late b
JOIN pg_temp.evaluation_first_late m USING (period, order_id, deadline)
WHERE b.strategy = 'deadline' AND m.strategy = 'milestone';

-- Pair the strategy-only slots in due-date order within each morning.
-- Each selected order is compared at most once, even when many slots differ.
CREATE TEMP TABLE strategy_only ON COMMIT DROP AS
    SELECT a.period, a.cutoff, a.strategy, a.rank, a.order_id, a.deadline,
           a.reason, a.action, a.outcome,
           row_number() OVER (
               PARTITION BY a.cutoff, a.strategy ORDER BY a.deadline, a.order_id COLLATE "C"
           ) AS swap_position
    FROM (SELECT e.*,count(*) OVER (PARTITION BY cutoff,order_id) AS selections
          FROM pg_temp.evaluation_slots e WHERE strategy IN ('deadline','milestone')) a
    WHERE selections = 1;
CREATE UNIQUE INDEX ON strategy_only(strategy,cutoff,swap_position);
ANALYZE strategy_only;

CREATE TEMP TABLE later_due ON COMMIT DROP AS
SELECT m.period, m.cutoff, m.order_id AS milestone_order_id, m.rank AS milestone_rank,
       m.deadline AS milestone_deadline, m.reason AS milestone_reason,
       m.action AS milestone_action, m.outcome AS milestone_outcome,
       b.order_id AS deadline_order_id, b.rank AS deadline_rank,
       b.deadline AS deadline_deadline, b.reason AS deadline_reason,
       b.action AS deadline_action, b.outcome AS deadline_outcome
FROM strategy_only m
JOIN strategy_only b USING (cutoff, swap_position)
WHERE m.strategy = 'milestone' AND b.strategy = 'deadline' AND m.deadline > b.deadline;
