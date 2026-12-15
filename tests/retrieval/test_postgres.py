from contextlib import nullcontext
from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

from fulfilment.retrieval import postgres
from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.search import DIMENSIONS, MODEL, Index


DISPATCH = "dispatch with the seller without a recorded handoff"
DAY = date(2018, 4, 1)


@pytest.fixture
def index():
    return Index(load_sections())


def stored_rows(index):
    return [
        (*record[:-1], json.dumps(record[-1]))
        for record in postgres._records(index).values()
    ]


def test_rebuild_leaves_matching_rows_intact(index):
    db = Mock()
    db.transaction.return_value = nullcontext()
    db.execute.return_value.fetchall.return_value = stored_rows(index)

    assert not postgres.rebuild(db, index)
    assert db.execute.call_count == 2
    assert db.execute.call_args_list[0].args[0].startswith("LOCK TABLE")
    db.cursor.assert_not_called()


def test_rebuild_replaces_an_incompatible_model(index):
    db = MagicMock()
    rows = stored_rows(index)
    first = rows[0]
    rows[0] = (*first[:-3], "superseded-model", *first[-2:])
    db.execute.return_value.fetchall.return_value = rows

    assert postgres.rebuild(db, index)
    assert db.execute.call_args.args[0] == "DELETE FROM retrieval.policy_vectors WHERE corpus = 'demo'"
    sql, params = db.cursor.return_value.__enter__.return_value.executemany.call_args.args
    assert sql.lstrip().startswith("INSERT INTO retrieval.policy_vectors")
    assert params == stored_rows(index)


def test_search_verifies_candidates_and_returns_original_sections(index):
    db = Mock()
    expected = index.search(DISPATCH, DAY, corpus="demo")
    assert expected and expected[0].policy_id == "dispatch" and expected[0].version == "2"
    ids = [section.evidence_id for section in expected]
    db.execute.return_value.fetchall.return_value = [(*row, ids) for row in stored_rows(index)]

    results = postgres.search(db, index, DISPATCH, DAY, corpus="demo")
    assert results == expected
    assert all(actual is original for actual, original in zip(results, expected, strict=True))
    _, params = db.execute.call_args.args
    assert params[:-1] == ("demo", DAY, DAY, MODEL, DIMENSIONS)
    assert len(json.loads(params[-1])) == DIMENSIONS


def test_search_rejects_a_tampered_row_or_ranking(index):
    db = Mock()
    rows = stored_rows(index)
    db.execute.return_value.fetchall.return_value = [(*row, []) for row in rows]
    with pytest.raises(ValueError, match="ranking differs"):
        postgres.search(db, index, DISPATCH, DAY, corpus="demo")

    rows[0] = (*rows[0][:-1], json.dumps([0.0] * DIMENSIONS))
    db.execute.return_value.fetchall.return_value = [(*row, []) for row in rows]
    with pytest.raises(ValueError, match="index differs"):
        postgres.search(db, index, DISPATCH, DAY, corpus="demo")


def test_search_skips_unauthorized_corpus(index):
    db = Mock()
    assert postgres.search(db, index, DISPATCH, DAY, corpus="production") == ()
    db.execute.assert_not_called()


def test_pgvector_exact_search_and_rebuild_in_scratch_database(index):
    dsn = os.getenv("FULFILMENT_RETRIEVAL_TEST_DSN")
    if not dsn:
        pytest.skip("Set FULFILMENT_RETRIEVAL_TEST_DSN to an isolated *_test database with pgvector")
    psycopg = pytest.importorskip("psycopg")
    root = Path(__file__).resolve().parents[2]
    migration = root / "sql/09_retrieval/migrate.sql"
    cases = json.loads((root / "tests/fixtures/policy_queries.json").read_text())
    begin, *ddl, commit = migration.read_text().splitlines()
    assert (begin, commit) == ("BEGIN;", "COMMIT;")
    with psycopg.connect(dsn, connect_timeout=5, autocommit=True) as db:
        assert db.info.dbname.endswith("_test")
        with db.transaction(force_rollback=True):
            assert db.execute("SELECT to_regnamespace('retrieval')").fetchone()[0] is None
            # The test owns the transaction and discards the schema and rows.
            db.execute("\n".join(ddl))
            assert postgres.rebuild(db, index)
            assert not postgres.rebuild(db, index)
            postgres.check(db, index)

            for raw_day, query, _ in cases:
                day = date.fromisoformat(raw_day)
                assert postgres.search(db, index, query, day, corpus="demo") == index.search(
                    query, day, corpus="demo", mode="vector"
                )

            section, *remaining = index.sections
            amended = Index([replace(section, text=section.text + " Check again."), *remaining])
            with pytest.raises(ValueError, match="index differs"):
                postgres.check(db, amended)
            assert postgres.rebuild(db, amended)
            assert not postgres.rebuild(db, amended)
            postgres.check(db, amended)
