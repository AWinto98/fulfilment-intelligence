\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL work_mem='48MB';
SELECT staging.assert_keys();
CREATE TEMP TABLE config AS SELECT timestamp '2018-10-31 23:59:59' AS observation_end;
CREATE TEMP TABLE mornings AS
SELECT d AS cutoff, CASE WHEN d < '2018-01-01' THEN 'development'
                         WHEN d < '2018-04-02' THEN 'validation' ELSE 'evaluation' END AS period
FROM generate_series(:'start'::date + time '09:00', :'stop'::date - 1 + time '09:00', interval '1 day') d;
CREATE TEMP TABLE timeline AS SELECT * FROM analytics.order_timeline;
CREATE TEMP TABLE links AS SELECT * FROM analytics.order_sellers;
CREATE INDEX ON timeline(order_purchase_timestamp);
ANALYZE timeline;
ANALYZE links;
ANALYZE mornings;
\ir snapshot.sql
\ir ../04_features/features.sql
\ir ../05_ranking/rank.sql
CREATE INDEX ON ranked(cutoff,strategy,rank) WHERE rank<=100;
ANALYZE ranked;
SELECT count(*) AS candidates, count(DISTINCT cutoff) AS active_days FROM features;
\ir ../06_evaluation/evaluate.sql
\ir export.sql
COMMIT;
