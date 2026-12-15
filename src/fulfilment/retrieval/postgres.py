"""Optional exact pgvector retrieval for the canonical synthetic demo corpus."""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
from struct import Struct
from typing import TYPE_CHECKING

from .corpus import Section, load_sections
from .search import DIMENSIONS, MAX_RESULTS, MODEL, Index, embed

if TYPE_CHECKING:
    from psycopg import Connection

_COLUMNS = (
    "evidence_id, corpus, policy_id, version, section, heading, body, owner, "
    "action, priority, starts_on, ends_before, digest, model, dimensions"
)
_INSERT = f"""
    INSERT INTO retrieval.policy_vectors ({_COLUMNS}, embedding)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::public.vector)
"""
_READ = f"SELECT {_COLUMNS}, embedding::text FROM retrieval.policy_vectors"
_RANK = f"""
    SELECT {_COLUMNS}, embedding::text, ARRAY(
        SELECT evidence_id
        FROM retrieval.policy_vectors
        WHERE corpus = %s AND starts_on <= %s AND (ends_before IS NULL OR %s < ends_before)
          AND model = %s AND dimensions = %s
        ORDER BY round((1 - (embedding OPERATOR(public.<=>) %s::public.vector))::numeric, 6) DESC,
                 priority DESC, policy_id COLLATE "C", version COLLATE "C", section COLLATE "C",
                 evidence_id COLLATE "C"
        LIMIT {MAX_RESULTS}
    )
    FROM retrieval.policy_vectors
"""
_FLOAT32 = Struct("!f")
_STALE = "Demo policy index differs from the local corpus or embedding model. Rebuild it."


def _float32(vector):
    return tuple(_FLOAT32.pack(value) for value in vector)


def _records(index: Index):
    records = {}
    for section in index.sections:
        if section.corpus != "demo":
            raise ValueError("PostgreSQL retrieval accepts only demo sections")
        records[section.evidence_id] = (
            section.evidence_id, section.corpus, section.policy_id, section.version,
            section.section, section.heading, section.text, section.owner, section.action,
            section.priority, section.start, section.end, section.digest, MODEL, DIMENSIONS,
            index.vector(section),
        )
    return records


def _matches(rows, records):
    if len(rows) != len(records):
        return False
    for row in rows:
        record = records.get(row[0])
        if record is None or row[:-1] != record[:-1]:
            return False
        if _float32(json.loads(row[-1])) != _float32(record[-1]):
            return False
    return True


def rebuild(conn: Connection, index: Index) -> bool:
    """Validate or atomically replace the demo snapshot. Return whether it changed."""
    records = _records(index)
    with conn.transaction():
        conn.execute("LOCK TABLE retrieval.policy_vectors IN SHARE ROW EXCLUSIVE MODE")
        if _matches(conn.execute(_READ).fetchall(), records):
            return False
        conn.execute("DELETE FROM retrieval.policy_vectors WHERE corpus = 'demo'")
        with conn.cursor() as cursor:
            cursor.executemany(_INSERT, [
                (*record[:-1], json.dumps(record[-1], allow_nan=False))
                for record in records.values()
            ])
    return True


def check(conn: Connection, index: Index) -> None:
    """Reject absent, stale or modified rows and incompatible embeddings."""
    records = _records(index)
    if not _matches(conn.execute(_READ).fetchall(), records):
        raise ValueError(_STALE)


def search(conn: Connection, index: Index, query: str, day: date, *, corpus: str) -> tuple[Section, ...]:
    """Get exact SQL candidates, then apply the local relevance gate and verify parity."""
    if corpus != "demo":
        return ()
    vector = embed(query)
    if not any(vector):
        return ()
    records = _records(index)
    rows = conn.execute(
        _RANK, (corpus, day, day, MODEL, DIMENSIONS, json.dumps(vector, allow_nan=False))
    ).fetchall()
    # Read integrity metadata and ranks in one statement snapshot, even during rebuilds.
    if not _matches([row[:-1] for row in rows], records):
        raise ValueError(_STALE)
    expected = index.search(query, day, corpus=corpus, mode="vector")
    ranked = rows[0][-1] if rows else []
    if ranked[:len(expected)] != [section.evidence_id for section in expected]:
        raise ValueError("PostgreSQL ranking differs from the local demo index")
    return expected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("rebuild", "check"))
    args = parser.parse_args()
    dsn = os.getenv("FULFILMENT_RETRIEVAL_DSN")
    if not dsn:
        parser.error("Set FULFILMENT_RETRIEVAL_DSN to the PostgreSQL demo database")
    try:
        import psycopg
    except ImportError:
        parser.error("Install the project's optional PostgreSQL driver psycopg")

    index = Index(load_sections())
    try:
        with psycopg.connect(dsn, connect_timeout=5) as conn:
            if args.command == "rebuild":
                status = "Rebuilt" if rebuild(conn, index) else "Verified existing"
            else:
                check(conn, index)
                status = "Verified"
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except psycopg.Error as exc:
        parser.exit(1, f"PostgreSQL policy index operation failed ({type(exc).__name__}).\n")
    print(f"{status} {len(index.sections)} demo sections with {MODEL} ({DIMENSIONS} dimensions).")


if __name__ == "__main__":
    main()
