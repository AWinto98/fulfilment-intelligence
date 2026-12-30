from datetime import datetime

import psycopg
import pytest

from scripts import compose_seed


def test_fixture_contains_all_native_demo_mornings_and_typed_values():
    rows = compose_seed.fixture_rows()
    assert {table: len(values) for table, values in rows.items()} == {
        "runs": 1, "mornings": 3, "candidates": 130, "rankings": 260,
    }
    assert set(rows["mornings"]) == {
        ("demo", datetime(2018, 4, 1, 9), 10),
        ("demo", datetime(2018, 5, 1, 9), 120),
        ("demo", datetime(2018, 5, 2, 9), 0),
    }
    columns = compose_seed.TABLES["candidates"].split(", ")
    earlier = next(dict(zip(columns, row, strict=True)) for row in rows["candidates"] if row[2] == "earlier-01")
    assert earlier["approved_at"] == datetime(2018, 4, 1, 7)
    assert earlier["handoff_at"] is None
    assert earlier["ambiguous"] is False


def test_requires_explicit_migration_transaction():
    assert compose_seed.migration_body("BEGIN;\nSELECT 1;\nCOMMIT;\n") == "\nSELECT 1;\n"
    with pytest.raises(compose_seed.BootstrapError):
        compose_seed.migration_body("BEGIN; SELECT 1;")


def test_database_failure_omits_credentials(monkeypatch, tmp_path):
    password = b"a" * 64
    path = tmp_path / "password"
    path.write_bytes(password)
    monkeypatch.setattr(compose_seed, "PASSWORD_FILE", path)

    def failed_connect(**kwargs):
        raise psycopg.OperationalError(f"diagnostic with secret {password.decode()}")

    monkeypatch.setattr(compose_seed.psycopg, "connect", failed_connect)
    with pytest.raises(SystemExit, match=r"Compose bootstrap failed in PostgreSQL \(connection error\)\.") as failure:
        compose_seed.main()
    assert password.decode() not in str(failure.value)
