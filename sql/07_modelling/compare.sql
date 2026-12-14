\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL work_mem='48MB';
SELECT staging.assert_keys();
CREATE TEMP TABLE config AS SELECT timestamp '2018-10-31 23:59:59' AS observation_end;
CREATE TEMP TABLE mornings AS SELECT d AS cutoff, 'evaluation' AS period
FROM generate_series(timestamp '2018-04-02 09:00',timestamp '2018-07-01 09:00',interval '1 day') d;
CREATE TEMP TABLE timeline AS SELECT * FROM analytics.order_timeline;
CREATE TEMP TABLE links AS SELECT * FROM analytics.order_sellers;
ANALYZE timeline;
ANALYZE links;
ANALYZE mornings;
\ir ../03_snapshots/snapshot.sql
\ir ../04_features/features.sql
\ir ../05_ranking/rank.sql
CREATE TEMP TABLE scores(cutoff timestamp, order_id text, deadline timestamp NOT NULL,
  risk double precision NOT NULL CHECK(risk BETWEEN 0 AND 1), rank bigint NOT NULL,
  PRIMARY KEY(cutoff,order_id));
\copy scores FROM 'scores.csv' CSV HEADER
ANALYZE scores;
DO $$
BEGIN
 IF EXISTS (SELECT FROM features FULL JOIN scores USING(cutoff,order_id)
            WHERE features.deadline IS DISTINCT FROM scores.deadline)
 OR EXISTS (SELECT FROM (SELECT rank,row_number() OVER
              (PARTITION BY cutoff ORDER BY risk DESC, deadline, order_id COLLATE "C") AS expected
              FROM scores) x WHERE rank <> expected)
 THEN RAISE EXCEPTION 'Scored universe or ordering mismatch'; END IF;
END $$;
-- Reuse exactly the same action routing as the deadline strategy.
INSERT INTO ranked
SELECT s.cutoff,s.order_id,'model',s.rank,NULL,
       'Model risk score ' || round(s.risk::numeric,4), r.action
FROM scores s JOIN ranked r USING(cutoff,order_id) WHERE r.strategy='deadline';
ANALYZE ranked;
\ir ../06_evaluation/evaluate.sql
\copy (SELECT * FROM metrics ORDER BY strategy) TO 'comparison.csv' CSV HEADER
\copy (SELECT * FROM outcome_counts ORDER BY strategy,outcome) TO 'outcomes.csv' CSV HEADER
\copy (SELECT q.cutoff,q.rank,q.order_id,s.deadline,s.risk,q.action FROM queue q JOIN scores s USING(cutoff,order_id) WHERE q.strategy='model' ORDER BY q.cutoff,q.rank) TO 'model_queue.csv' CSV HEADER
TABLE metrics;
ROLLBACK;
