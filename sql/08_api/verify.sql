-- Run only in the disposable cluster created by scripts/test_api_postgres.sh.
SET SESSION AUTHORIZATION api_test_login;

DO $inheritance$
BEGIN
    IF has_schema_privilege('api', 'USAGE') THEN
        RAISE EXCEPTION 'dedicated login must explicitly set the reader role';
    END IF;
END;
$inheritance$;

SET ROLE fulfilment_reader;

DO $access$
DECLARE
    query text;
BEGIN
    IF current_user <> 'fulfilment_reader' OR session_user <> 'api_test_login' THEN
        RAISE EXCEPTION 'access must be tested as the reader';
    END IF;

    IF (SELECT count(*) FROM api.runs) <> 2 OR (SELECT eligible FROM api.mornings
        WHERE run_id = 'fixture' AND cutoff = '2018-05-29T09:00:00') IS DISTINCT FROM 0
       OR EXISTS (SELECT 1 FROM api.rankings
                  WHERE run_id = 'fixture' AND cutoff = '2018-05-29T09:00:00') THEN
        RAISE EXCEPTION 'the empty morning was lost';
    END IF;

    IF (SELECT array_agg(rank ORDER BY rank) FROM (
            SELECT rank FROM api.rankings
            WHERE run_id = 'fixture' AND cutoff = '2018-05-17T09:00:00' AND strategy = 'deadline'
              AND rank > 100 ORDER BY rank LIMIT 3
        ) AS page) IS DISTINCT FROM ARRAY[101, 102, 103] THEN
        RAISE EXCEPTION 'the reader cannot access ranks beyond the canonical capacity';
    END IF;

    IF (SELECT count(*) FROM api.candidates
        WHERE run_id = 'fixture' AND cutoff = '2018-05-17T09:00:00' AND seller_id = 'seller-1') <> 8
       OR NOT EXISTS (SELECT 1 FROM api.candidates
                      WHERE run_id = 'fixture' AND cutoff = '2018-05-17T09:00:00'
                        AND order_id = '00001' AND approved_at <= cutoff AND handoff_at IS NULL) THEN
        RAISE EXCEPTION 'the reader did not get the expected entity rows';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'api'
        GROUP BY table_name
        HAVING string_agg(column_name, ',' ORDER BY ordinal_position) IS DISTINCT FROM
            CASE table_name
                WHEN 'runs' THEN 'run_id,source,feature_hash,capacity,reentry'
                WHEN 'mornings' THEN 'run_id,cutoff,eligible'
                WHEN 'candidates' THEN 'run_id,cutoff,order_id,deadline,age_hours,remaining_hours,approved_at,handoff_at,milestone,ambiguous,seller_count,seller_id,seller_n,seller_rate,market_rate,action'
                WHEN 'rankings' THEN 'run_id,cutoff,strategy,rank,order_id,score,reason'
            END
    ) THEN
        RAISE EXCEPTION 'the reader schema exposes an unexpected column or relation';
    END IF;

    IF has_schema_privilege('api', 'CREATE') OR has_schema_privilege('api_data', 'USAGE')
       OR has_schema_privilege('raw', 'USAGE') OR has_schema_privilege('evaluation', 'USAGE')
       OR EXISTS (
           SELECT 1 FROM information_schema.table_privileges
           WHERE table_schema = 'api' AND privilege_type <> 'SELECT'
       ) THEN
        RAISE EXCEPTION 'the reader has an unexpected privilege';
    END IF;

    FOREACH query IN ARRAY ARRAY[
        'SELECT order_id FROM raw.orders',
        'SELECT late FROM evaluation.labels',
        'SELECT run_id FROM api_data.runs',
        'INSERT INTO api.runs VALUES (''other'', ''fixture'', ''hash'', 100, ''daily'')',
        'UPDATE api.mornings SET eligible = 0',
        'DELETE FROM api.candidates',
        'TRUNCATE api_data.rankings',
        'CREATE TABLE api.unsanctioned (id integer)'
    ] LOOP
        BEGIN
            EXECUTE query;
            RAISE EXCEPTION 'the reader executed a forbidden statement';
        EXCEPTION WHEN insufficient_privilege THEN
            NULL;
        END;
    END LOOP;
END;
$access$;

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT r.rank, r.order_id, c.deadline, r.reason
FROM api.rankings AS r JOIN api.candidates AS c USING (run_id, cutoff, order_id)
WHERE r.run_id = 'fixture' AND r.cutoff = '2018-05-17T09:00:00' AND r.strategy = 'deadline'
  AND r.rank > 100 AND r.rank <= 500
ORDER BY r.rank LIMIT 25;

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT r.rank, r.order_id, c.deadline, r.reason
FROM api.rankings AS r JOIN api.candidates AS c USING (run_id, cutoff, order_id)
WHERE r.run_id = 'fixture' AND r.cutoff = '2018-05-17T09:00:00' AND r.strategy = 'deadline'
  AND r.order_id = '00100';

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT seller_n, seller_rate, market_rate, count(*) AS orders FROM api.candidates
WHERE run_id = 'fixture' AND cutoff = '2018-05-17T09:00:00' AND seller_id = 'seller-1'
GROUP BY seller_n, seller_rate, market_rate LIMIT 2;

SELECT 'API_POSTGRES_VERIFIED' AS result;
