BEGIN;

DO $role$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'fulfilment_reader') THEN
        CREATE ROLE fulfilment_reader NOLOGIN;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles AS reader
        WHERE reader.rolname = 'fulfilment_reader'
          AND (reader.rolcanlogin OR reader.rolsuper OR reader.rolcreatedb
               OR reader.rolcreaterole OR reader.rolreplication OR reader.rolbypassrls
               OR EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members AS membership
                          WHERE membership.member = reader.oid))
    ) THEN
        RAISE EXCEPTION 'fulfilment_reader must be an unprivileged NOLOGIN role';
    END IF;
END;
$role$;

CREATE SCHEMA IF NOT EXISTS api_data;
CREATE SCHEMA IF NOT EXISTS api;

-- Import only materialised as-of snapshots and full operational ranks.
CREATE TABLE IF NOT EXISTS api_data.runs (
    run_id text PRIMARY KEY,
    source text NOT NULL,
    feature_hash text NOT NULL,
    capacity integer NOT NULL CHECK (capacity = 100),
    reentry text NOT NULL CHECK (reentry = 'daily')
);

CREATE TABLE IF NOT EXISTS api_data.mornings (
    run_id text NOT NULL REFERENCES api_data.runs (run_id) ON DELETE CASCADE,
    cutoff timestamp NOT NULL,
    eligible integer NOT NULL CHECK (eligible >= 0),
    PRIMARY KEY (run_id, cutoff)
);

CREATE TABLE IF NOT EXISTS api_data.candidates (
    run_id text NOT NULL,
    cutoff timestamp NOT NULL,
    order_id text NOT NULL,
    deadline timestamp NOT NULL CHECK (deadline > cutoff),
    age_hours double precision NOT NULL CHECK (age_hours >= 0),
    remaining_hours double precision NOT NULL CHECK (remaining_hours > 0),
    approved_at timestamp CHECK (approved_at <= cutoff),
    handoff_at timestamp CHECK (handoff_at <= cutoff),
    milestone text NOT NULL,
    ambiguous boolean NOT NULL,
    seller_count integer NOT NULL CHECK (seller_count >= 0),
    seller_id text,
    seller_n integer NOT NULL CHECK (seller_n >= 0),
    seller_rate double precision NOT NULL CHECK (seller_rate BETWEEN 0 AND 1),
    market_rate double precision NOT NULL CHECK (market_rate BETWEEN 0 AND 1),
    action text NOT NULL,
    PRIMARY KEY (run_id, cutoff, order_id),
    FOREIGN KEY (run_id, cutoff) REFERENCES api_data.mornings (run_id, cutoff) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS api_data.rankings (
    run_id text NOT NULL,
    cutoff timestamp NOT NULL,
    strategy text NOT NULL CHECK (strategy IN ('deadline', 'milestone')),
    rank integer NOT NULL CHECK (rank > 0),
    order_id text NOT NULL,
    score integer NOT NULL,
    reason text NOT NULL,
    PRIMARY KEY (run_id, cutoff, strategy, rank),
    UNIQUE (run_id, cutoff, order_id, strategy),
    FOREIGN KEY (run_id, cutoff, order_id)
        REFERENCES api_data.candidates (run_id, cutoff, order_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS candidates_seller_idx
    ON api_data.candidates (run_id, cutoff, seller_id)
    WHERE seller_id IS NOT NULL;

CREATE OR REPLACE VIEW api.runs AS
SELECT run_id, source, feature_hash, capacity, reentry
FROM api_data.runs;

CREATE OR REPLACE VIEW api.mornings AS
SELECT run_id, cutoff, eligible
FROM api_data.mornings;

CREATE OR REPLACE VIEW api.candidates AS
SELECT run_id, cutoff, order_id, deadline, age_hours, remaining_hours, approved_at, handoff_at,
       milestone, ambiguous, seller_count, seller_id, seller_n, seller_rate, market_rate, action
FROM api_data.candidates;

CREATE OR REPLACE VIEW api.rankings AS
SELECT run_id, cutoff, strategy, rank, order_id, score, reason
FROM api_data.rankings;

REVOKE ALL ON SCHEMA api_data, api FROM PUBLIC, fulfilment_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA api_data, api FROM PUBLIC, fulfilment_reader;
GRANT USAGE ON SCHEMA api TO fulfilment_reader;
GRANT SELECT ON api.runs, api.mornings, api.candidates, api.rankings TO fulfilment_reader;

DO $protected$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_namespace AS schema
        WHERE schema.nspname IN ('raw', 'staging', 'analytics', 'evaluation')
          AND pg_catalog.has_schema_privilege('fulfilment_reader', schema.oid, 'USAGE')
    ) THEN
        RAISE EXCEPTION 'fulfilment_reader has access to a protected fulfilment schema';
    END IF;
END;
$protected$;

COMMIT;
