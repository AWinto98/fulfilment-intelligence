BEGIN;

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE SCHEMA IF NOT EXISTS retrieval;

CREATE TABLE IF NOT EXISTS retrieval.policy_vectors (
    evidence_id text PRIMARY KEY,
    corpus text NOT NULL CHECK (corpus = 'demo'),
    policy_id text NOT NULL,
    version text NOT NULL,
    section text NOT NULL,
    heading text NOT NULL,
    body text NOT NULL,
    owner text NOT NULL,
    action text NOT NULL,
    priority integer NOT NULL,
    starts_on date NOT NULL,
    ends_before date CHECK (ends_before > starts_on),
    digest text NOT NULL,
    model text NOT NULL,
    dimensions integer NOT NULL CHECK (dimensions > 0),
    embedding public.vector NOT NULL CHECK (public.vector_dims(embedding) = dimensions),
    UNIQUE (corpus, policy_id, version, section)
);

COMMIT;
