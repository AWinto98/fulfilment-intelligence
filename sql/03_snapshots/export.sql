-- Client-side exports in a new, private per-run directory.
CREATE TEMP VIEW selected AS
SELECT r.cutoff,r.strategy,r.rank,r.order_id,f.deadline,f.milestone,r.score,r.reason,r.action
FROM queue r JOIN features f USING(cutoff,order_id);
\copy (SELECT * FROM selected ORDER BY cutoff,strategy,rank) TO 'queue.csv' CSV HEADER
\copy (SELECT * FROM features ORDER BY cutoff,order_id) TO 'features.csv' CSV HEADER
\copy (SELECT cutoff,strategy,rank,order_id,score FROM ranked ORDER BY cutoff,strategy,rank) TO 'ranks.csv' CSV HEADER
\copy (SELECT * FROM metrics ORDER BY period,strategy) TO 'metrics.csv' CSV HEADER
\copy (SELECT * FROM outcome_counts ORDER BY period,strategy,outcome) TO 'outcomes.csv' CSV HEADER
\copy (SELECT * FROM paired ORDER BY period,order_id) TO 'paired.csv' CSV HEADER
\copy (SELECT * FROM later_due ORDER BY cutoff,milestone_rank) TO 'later_due.csv' CSV HEADER
\copy (SELECT fingerprint, min(cutoff) AS first_cutoff,max(cutoff) AS last_cutoff,count(*) AS days, observation_end,100 AS capacity,'daily' AS reentry,'features-v1' AS features,'deadline-v1' AS baseline,'milestone-v1' AS alternative FROM raw.load_manifest CROSS JOIN mornings CROSS JOIN config GROUP BY fingerprint,observation_end) TO 'manifest.csv' CSV HEADER
TABLE metrics;
