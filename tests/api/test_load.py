import csv
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3

import pytest

from fulfilment.api.load import load_run

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "src/fulfilment/api/schema.sql"
FIRST = "2017-04-03 09:00:00"
SECOND = "2017-04-04 09:00:00"
DEADLINE = "2017-04-05 00:00:00"
ACTION = "Recorded carrier handoff; carrier follow-up"
REASONS = {
    "deadline": f"Earliest promised delivery deadline, then order ID; {ACTION}",
    "milestone": f"1 point: at most 48 hours to deadline; {ACTION}",
}


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.reader(stream))


@pytest.fixture
def db():
    with sqlite3.connect(":memory:") as conn:
        conn.executescript(SCHEMA.read_text())
        yield conn
    conn.close()


@pytest.fixture
def run(tmp_path):
    path = tmp_path / "synthetic-run"
    path.mkdir()
    (path / "run_id.txt").write_text(f"{path.name}\n")
    (path / "code.sha256").write_text("Simulation completion marker\n")
    write_csv(path / "manifest.csv", [
        "fingerprint first_cutoff last_cutoff days observation_end capacity reentry features baseline alternative".split(),
        ["a" * 64, FIRST, SECOND, 2, "2018-10-31 23:59:59", 100, "daily",
         "features-v1", "deadline-v1", "milestone-v1"],
    ])
    write_csv(path / "features.csv", [
        "cutoff order_id deadline age_hours remaining_hours approved_at handoff_at milestone ambiguous seller_count "
        "seller_rate market_rate seller_n seller_id".split(),
        [FIRST, "0001", DEADLINE, 24, 39, "2017-04-02 12:00:00", FIRST, "Carrier handoff", "f",
         1, "0.5", "0.5", 3, "0010"],
    ])
    write_csv(path / "ranks.csv", [
        ["cutoff", "strategy", "rank", "order_id", "score"],
        [FIRST, "deadline", 1, "0001", 0],
        [FIRST, "milestone", 1, "0001", 1],
    ])
    write_csv(path / "queue.csv", [
        ["cutoff", "strategy", "rank", "order_id", "deadline", "milestone", "score", "reason", "action"],
        [FIRST, "deadline", 1, "0001", DEADLINE, "Carrier handoff", 0, REASONS["deadline"], ACTION],
        [FIRST, "milestone", 1, "0001", DEADLINE, "Carrier handoff", 1, REASONS["milestone"], ACTION],
    ])
    return path


def test_import_preserves_empty_mornings_and_transaction(db, run):
    assert load_run(db, run) == run.name
    feature_hash = hashlib.sha256((run / "features.csv").read_bytes()).hexdigest()
    assert db.execute("SELECT * FROM runs").fetchone() == (
        run.name, "a" * 64, feature_hash, 100, "daily",
    )
    assert db.execute("SELECT cutoff, eligible FROM mornings ORDER BY cutoff").fetchall() == [
        (FIRST, 1), (SECOND, 0),
    ]
    assert db.execute("SELECT order_id, seller_id, handoff_at, action FROM candidates").fetchone() == (
        "0001", "0010", FIRST, ACTION,
    )
    assert db.execute("SELECT strategy, rank, reason FROM rankings ORDER BY strategy").fetchall() == [
        ("deadline", 1, REASONS["deadline"]), ("milestone", 1, REASONS["milestone"]),
    ]
    db.rollback()
    assert db.execute("SELECT count(*) FROM runs").fetchone() == (0,)


def test_reconstructs_reasons_beyond_saved_queue(db, run):
    features = read_csv(run / "features.csv")
    ranks = read_csv(run / "ranks.csv")
    queue = read_csv(run / "queue.csv")
    order_ids = [f"{order:04}" for order in range(1, 102)]
    write_csv(run / "features.csv", [features[0]] + [
        [FIRST, order, *features[1][2:]] for order in order_ids
    ])
    write_csv(run / "ranks.csv", [ranks[0]] + [
        [FIRST, strategy, rank, order, score]
        for _, strategy, _, _, score in ranks[1:]
        for rank, order in enumerate(order_ids, 1)
    ])
    write_csv(run / "queue.csv", [queue[0]] + [
        [FIRST, saved[1], rank, order, *saved[4:]]
        for saved in queue[1:]
        for rank, order in enumerate(order_ids[:100], 1)
    ])

    with db:
        load_run(db, run)
    assert db.execute(
        "SELECT strategy, order_id, reason FROM rankings WHERE rank=101 ORDER BY strategy",
    ).fetchall() == [
        ("deadline", "0101", REASONS["deadline"]), ("milestone", "0101", REASONS["milestone"]),
    ]


@pytest.mark.parametrize(("file", "row", "field", "replacement", "message"), [
    ("manifest.csv", 1, 3, "3", "consecutive"),
    ("features.csv", 1, 0, "2017-04-05 09:00:00", "outside the run"),
    ("features.csv", 1, 2, FIRST, "eligibility"),
    ("features.csv", 1, 3, "-1", "eligibility"),
    ("features.csv", 1, 4, "38", "eligibility"),
    ("features.csv", 1, 5, "2017-04-03 09:00:01", "eligibility"),
    ("features.csv", 1, 6, "2017-04-03 09:00:01", "eligibility"),
    ("features.csv", 1, 7, "Approved", "milestone"),
    ("features.csv", 1, 10, "NaN", "seller history"),
    ("ranks.csv", 1, 2, "2", "ranks.csv"),
    ("ranks.csv", 1, 3, "0002", "ranks.csv"),
    ("ranks.csv", 2, 4, "0", "ranks.csv"),
    ("queue.csv", 1, 7, "Unverified reason", "queue.csv"),
    ("queue.csv", 2, 8, "Unverified action", "queue.csv"),
])
def test_rejects_inconsistent_exports(db, run, file, row, field, replacement, message):
    rows = read_csv(run / file)
    rows[row][field] = replacement
    write_csv(run / file, rows)
    with pytest.raises(ValueError, match=message), db:
        load_run(db, run)
    assert db.execute("SELECT count(*) FROM runs").fetchone() == (0,)


@pytest.mark.parametrize("file", ["ranks.csv", "queue.csv"])
def test_rejects_missing_selected_row(db, run, file):
    write_csv(run / file, read_csv(run / file)[:-1])
    with pytest.raises(ValueError, match=file), db:
        load_run(db, run)


def test_requires_matching_run_id(db, run):
    (run / "run_id.txt").write_text("different-id\n")
    with pytest.raises(ValueError, match="matching run_id"):
        load_run(db, run)


@pytest.mark.skipif(os.getenv("FULFILMENT_PRIVATE_TESTS") != "1", reason="Private data checks require opt-in")
def test_import_real_morning(db, tmp_path):
    sources = sorted((ROOT / "artifacts/simulation").glob("2017-04-03-2017-04-04.*"))
    if not sources:
        pytest.skip("private one-morning Phase 3 replay is unavailable")
    source = sources[0]
    run = tmp_path / source.name
    run.mkdir()
    for name in ("code.sha256", "manifest.csv", "features.csv", "ranks.csv", "queue.csv"):
        shutil.copyfile(source / name, run / name)
    # The earliest saved one-morning replay predates run_id.txt.
    (run / "run_id.txt").write_text(run.name + "\n")

    with db:
        assert load_run(db, run) == run.name
    assert db.execute("SELECT cutoff, eligible FROM mornings").fetchone() == (FIRST, 1126)
    selected = read_csv(run / "queue.csv")
    assert db.execute("""
        SELECT r.cutoff, r.strategy, CAST(r.rank AS TEXT), r.order_id,
               c.deadline, c.milestone, CAST(r.score AS TEXT), r.reason, c.action
        FROM rankings r JOIN candidates c USING (run_id, cutoff, order_id)
        WHERE r.rank <= 100 ORDER BY r.strategy, r.rank
    """).fetchall() == [tuple(row) for row in selected[1:]]
    for strategy in REASONS:
        assert db.execute(
            "SELECT count(*), max(rank) FROM rankings WHERE strategy=?", (strategy,),
        ).fetchone() == (1126, 1126)
        reason, action = db.execute("""
            SELECT r.reason, c.action FROM rankings r JOIN candidates c USING (run_id, cutoff, order_id)
            WHERE r.strategy=? AND r.rank=101
        """, (strategy,)).fetchone()
        assert reason.endswith(f"; {action}")
        if strategy == "deadline":
            assert reason == f"Earliest promised delivery deadline, then order ID; {action}"


@pytest.mark.parametrize(("column", "message"), [(12, "seller"), (11, "market")])
def test_reject_conflicting_history(db, run, column, message):
    rows = read_csv(run / "features.csv")
    second = rows[1].copy()
    second[1] = "0002"
    if column == 12:
        second[column] = "4"
    else:
        second[10] = second[column] = "0.4"
    write_csv(run / "features.csv", [*rows, second])
    with pytest.raises(ValueError, match=message), db:
        load_run(db, run)


def test_invalid_run_name(db, run):
    renamed = run.rename(run.with_name("bad run"))
    (renamed / "run_id.txt").write_text(renamed.name)
    with pytest.raises(ValueError, match="identifier"):
        load_run(db, renamed)


@pytest.mark.parametrize("field", [1, 13])
def test_unaddressable_entity_ids(db, run, field):
    rows = read_csv(run / "features.csv")
    rows[1][field] = "id/not-routable"
    write_csv(run / "features.csv", rows)
    with pytest.raises(ValueError), db:
        load_run(db, run)


def test_isolated_postgres(run, monkeypatch):
    """Run only inside the disposable cluster started by test_api_postgres.sh."""
    import os
    import psycopg
    from fastapi.testclient import TestClient
    from fulfilment.api.main import create_app

    cluster = os.environ.get("API_TEST_CLUSTER")
    if not cluster or cluster != os.getenv("PGHOST"):
        pytest.skip("Use scripts/test_api_postgres.sh for the isolated PostgreSQL test")
    assert Path(cluster).resolve().parent == ROOT / ".local/scratch"
    assert Path(cluster).name.startswith("pg.")
    with psycopg.connect(connect_timeout=3) as db:
        assert db.execute("SHOW data_directory").fetchone()[0] == str(Path(cluster) / "data")
        load_run(db, run)
    monkeypatch.setenv("API_BACKEND", "postgres")
    monkeypatch.setenv("PGUSER", "api_test_login")
    monkeypatch.delenv("API_EXPLANATIONS", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/ready").status_code == 200
        params = {"run_id": run.name, "cutoff": FIRST.replace(" ", "T")}
        result = client.get("/v1/queue", params=params).json()
        assert result["orders"][0]["order_id"] == "0001"
        assert client.get("/v1/sellers/0010", params=params).json()["observed_deliveries"] == 3
        assert client.get("/v1/capacity-comparison", params=params).json()["shared_orders"] == 1
        page = client.get("/v1/queue", params={"run_id": "fixture", "cutoff": "2018-05-17T09:00:00",
                                              "capacity": 250, "offset": 100, "limit": 10}).json()
        assert [o["rank"] for o in page["orders"]] == list(range(101, 111))
