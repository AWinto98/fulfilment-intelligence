-- On day one the milestone queue gives the slot to the later, ultimately late
-- order. On day two both strategies select it. Check the 24-hour gain.
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE config AS SELECT timestamp '2018-10-31' AS observation_end;
CREATE TEMP TABLE mornings AS SELECT d AS cutoff,'fixture' AS period
FROM generate_series(timestamp '2018-01-01 09:00',timestamp '2018-01-02 09:00','1 day') d;
CREATE TEMP TABLE timeline (LIKE analytics.order_timeline);
INSERT INTO timeline(order_id,order_purchase_timestamp,order_estimated_delivery_date,
                     order_delivered_customer_date,order_status)
VALUES ('early','2018-01-01','2018-01-01','2018-01-01 10:00','delivered'),
       ('later','2018-01-01','2018-01-03','2018-01-05','delivered');
CREATE TEMP TABLE queue AS
SELECT cutoff,strategy,order_id,1 AS rank,'fixture' AS reason,'review' AS action
FROM (VALUES (timestamp '2018-01-01 09:00','deadline','early'),
             (timestamp '2018-01-01 09:00','milestone','later'),
             (timestamp '2018-01-02 09:00','deadline','later'),
             (timestamp '2018-01-02 09:00','milestone','later')) q(cutoff,strategy,order_id);
CREATE TEMP TABLE features AS SELECT DISTINCT cutoff, order_id,
 order_estimated_delivery_date + interval '1 day' AS deadline FROM queue JOIN timeline USING(order_id);
\ir ../../sql/06_evaluation/evaluate.sql
DO $$
BEGIN
 IF (SELECT count(*) FROM paired WHERE lead_gain_hours=24)<>1
 OR (SELECT count(*) FROM later_due WHERE milestone_order_id='later' AND deadline_order_id='early'
       AND milestone_outcome='confirmed_late' AND deadline_outcome='confirmed_on_time')<>1
 THEN RAISE EXCEPTION 'Paired comparison mismatch'; END IF;
END $$;
ROLLBACK;
