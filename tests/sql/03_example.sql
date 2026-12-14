-- Export only the Phase 1 synthetic IDs. Run from the repository root.
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE timeline AS SELECT * FROM analytics.order_timeline
 WHERE order_id IN ('order_multi','order_single_a','order_single_b','order_cancelled');
CREATE TEMP TABLE links AS SELECT * FROM analytics.order_sellers JOIN
 (SELECT order_id FROM timeline) t USING(order_id);
CREATE TEMP TABLE mornings AS SELECT timestamp '2017-01-05 09:00' AS cutoff;
\ir ../../sql/03_snapshots/snapshot.sql
\ir ../../sql/04_features/features.sql
\ir ../../sql/05_ranking/rank.sql
CREATE TEMP VIEW example AS
SELECT cutoff,rank,order_id,deadline,milestone,score,reason,action
FROM queue JOIN features USING(cutoff,order_id) WHERE strategy='milestone' ORDER BY rank;
DO $$
BEGIN
 IF (SELECT count(*) FROM example)<>4 THEN RAISE EXCEPTION 'Expected synthetic orders'; END IF;
END $$;
\copy (SELECT * FROM example ORDER BY rank) TO 'reports/examples/morning.csv' CSV HEADER
ROLLBACK;
