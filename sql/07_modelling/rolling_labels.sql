-- Inputs are order events and exclusive label boundaries in dataset wall time.
-- Undated final statuses cannot determine historical label availability.
SELECT b.boundary, e.order_id,
       CASE WHEN e.received_at >= e.deadline THEN 1 ELSE 0 END AS target
FROM events AS e CROSS JOIN boundaries AS b
WHERE e.received_at >= e.purchased_at
  AND e.received_at < b.boundary
  AND e.deadline IS NOT NULL
  AND (e.handoff_at IS NULL OR e.handoff_at <= e.received_at OR e.handoff_at >= b.boundary)
