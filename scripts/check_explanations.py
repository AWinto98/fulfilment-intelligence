"""Audit the local explanation store without displaying order records."""
import argparse
import csv
from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3

from fulfilment.ml.explain import CACHE, DEFAULT_MODEL, Lookup, version
from fulfilment.ml.train import digest
from fulfilment.ml.treeshap import MARGIN_ATOL, SCORE_ATOL


def check_snapshot(run, record):
    cutoff = datetime.fromisoformat(record["cutoff"])
    with (run / "features.csv").open(newline="") as source:
        row = next(r for r in csv.DictReader(source) if r["order_id"] == record["order_id"]
                   and r["cutoff"] == str(cutoff))

    def elapsed(key):
        return (cutoff - datetime.fromisoformat(row[key])).total_seconds() / 3600 if row[key] else 0

    expected = {
        "age_hours": float(row["age_hours"]),
        "remaining_hours": (datetime.fromisoformat(row["deadline"]) - cutoff).total_seconds() / 3600,
        "approved": bool(row["approved_at"]), "handed_off": bool(row["handoff_at"]),
        "hours_since_approval": elapsed("approved_at"), "hours_since_handoff": elapsed("handoff_at"),
        "seller_count": int(row["seller_count"]), "seller_n": int(row["seller_n"]),
        "seller_rate_delta": float(row["seller_rate"]) - float(row["market_rate"]),
        "ambiguous": row["ambiguous"] == "t",
    }
    values = {k: v for f in record["factors"] for k, v in f["value"].items()}
    if values.keys() != expected.keys() or any(not math.isclose(v, values[k], abs_tol=1e-10)
                                               for k, v in expected.items()):
        raise ValueError("First queue snapshot differs from SQL")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    expected = version(args.model)
    if args.run.name != expected.run_id or digest(args.run / "features.csv") != expected.feature_hash:
        raise ValueError("Run mismatch")
    service = Lookup(args.output, args.model, expected)
    with closing(sqlite3.connect((args.output / CACHE).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        count = 0
        max_score_error = 0.
        for raw, score in db.execute("SELECT explanation, risk FROM snapshots WHERE rank <= 100"):
            item = json.loads(raw)
            margin = item["base_value"] + math.fsum(f["contribution"] for f in item["factors"])
            if abs(margin - item["margin"]) > MARGIN_ATOL:
                raise ValueError("Stored margin drift")
            max_score_error = max(max_score_error, abs(score - 1 / (1 + math.exp(-margin))))
            count += 1
        if count != 9100 or max_score_error > SCORE_ATOL:
            raise ValueError("Stored queue size or score drift")
        for rank in [1, 101]:
            day, order, risk = db.execute(
                "SELECT cutoff,order_id,risk FROM snapshots WHERE rank=? ORDER BY cutoff LIMIT 1",
                (rank,)).fetchone()
            result = service.get(day, order, "")
            if result["status"] != "available" or abs(result["score"] - risk) > SCORE_ATOL:
                raise ValueError("Lookup verification failed")
            if rank == 1:
                check_snapshot(args.run, result)
    print(f"Verified {count} queued records, first snapshot and on-demand lookup. "
          f"Maximum score error {max_score_error:.3g}.")


if __name__ == "__main__":
    main()
