\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE timeline (LIKE analytics.order_timeline);
CREATE TEMP TABLE config AS SELECT timestamp '2018-10-31' observation_end;
CREATE TEMP TABLE mornings AS SELECT d AS cutoff,'fixture' AS period
FROM generate_series(timestamp '2018-01-01 09:00',timestamp '2018-01-02 09:00','1 day') d;
INSERT INTO timeline(order_id,order_purchase_timestamp,order_approved_at,order_estimated_delivery_date,
                     order_delivered_customer_date,order_status,seller_count) VALUES
('late','2017-12-29','2017-12-30','2018-01-02','2018-01-03','delivered',1),
('cancel','2018-01-01 09:00',NULL,'2018-01-04',NULL,'canceled',1);
CREATE TEMP TABLE links AS SELECT order_id,'shop'::text AS seller_id FROM timeline;
\ir ../../sql/03_snapshots/snapshot.sql
\ir ../../sql/04_features/features.sql
\ir ../../sql/05_ranking/rank.sql
\ir ../../sql/06_evaluation/evaluate.sql
-- Both days contain one late order and one cancellation. Midnight is late.
DO $$
BEGIN
 IF (SELECT count(*) FROM metrics WHERE used_slots=4 AND unused_slots=196 AND repeat_slots=2
     AND known_outcome_coverage=0.5 AND confirmed_late_slot_share=0.5
     AND unique_confirmed_late_orders=1 AND median_first_alert_hours=39) <> 2
 OR (SELECT count(*) FROM outcome_counts WHERE outcome='cancelled' AND slots=2)<>2
 OR (SELECT count(*) FROM paired WHERE lead_gain_hours=0)<>1
 THEN RAISE EXCEPTION 'Two-day accounting mismatch'; END IF;
END $$;
CREATE TEMP TABLE original AS SELECT f.*,strategy,rank,score,reason,action
FROM features f JOIN ranked USING(cutoff,order_id);
UPDATE timeline SET order_delivered_carrier_date='2018-01-02 11:00',
 order_delivered_customer_date='2018-01-02 12:00',order_status='delivered';
DROP VIEW queue;
DROP TABLE ranked,features,support,market,history,receipts,snapshots;
\ir ../../sql/03_snapshots/snapshot.sql
\ir ../../sql/04_features/features.sql
\ir ../../sql/05_ranking/rank.sql
DO $$
BEGIN
 IF EXISTS (
   WITH replay AS (SELECT f.*,strategy,rank,score,reason,action FROM features f JOIN ranked USING(cutoff,order_id))
   (TABLE original EXCEPT ALL TABLE replay) UNION ALL (TABLE replay EXCEPT ALL TABLE original)
 ) THEN RAISE EXCEPTION 'Future events changed ranking inputs or outputs'; END IF;
END $$;
ROLLBACK;
