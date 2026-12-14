"""Read-only v1 explanations. Attribution never supplies a ranking input."""
import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from time import perf_counter
from urllib.parse import quote

import numpy as np
import pandas as pd

from .data import FEATURES, TEST_START, TEST_STOP, VALIDATION_START, read_features
from .factors import FEATURE_MAP, describe, fallback
from .metrics import rank
from .train import digest, restore, save
from .treeshap import MARGIN_ATOL, SCORE_ATOL, contributions

BATCH = 100
KEY = ["cutoff", "order_id", "deadline"]
CACHE = "explanations.sqlite"
FORMAT = "tree-v1"
DEFAULT_MODEL = Path("artifacts/ml/v1")


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True)
class Version:
    run_id: str
    source: str
    feature_hash: str
    schema: str
    model_sha256: str
    format: str = FORMAT


def version(model_dir):
    frozen = json.loads((model_dir / "freeze.json").read_text())
    if (frozen["mode"] != "train" or frozen["schema"] != FEATURES
            or frozen["predictors"] != ",".join(FEATURES)
            or frozen["selected"]["settings"]["family"] != "xgboost"
            or frozen["lock"] != digest(Path("uv.lock"))
            or pd.Timestamp(frozen["train_end"]) != VALIDATION_START
            or pd.Timestamp(frozen["validation_end"]) != TEST_START
            or pd.Timestamp(frozen["test_end"]) != TEST_STOP):
        raise ValueError("Unsupported frozen model or schema")
    schema = hashlib.sha256(encode([FEATURES, FEATURE_MAP]).encode()).hexdigest()
    return Version(frozen["simulation"], frozen["source"], frozen["feature_hash"], schema,
                   frozen["model_sha256"])


def load_model(model_dir, expected):
    if expected != version(model_dir):
        raise ValueError("Incompatible explanation version")
    fixture = pd.read_csv(model_dir / "fixture.csv")
    if (list(fixture.columns) != [*FEATURES, "risk"] or len(fixture) != 12
            or not np.isfinite(fixture.to_numpy(dtype=float)).all()):
        raise ValueError("Invalid v1 score fixture")
    model, _ = restore(model_dir, {"model_sha256": expected.model_sha256})
    contributions(model, fixture[FEATURES])
    return model


def candidates(run, model_dir, expected, model):
    if (run.name != expected.run_id or digest(run / "features.csv") != expected.feature_hash
            or pd.read_csv(run / "manifest.csv").fingerprint.item() != expected.source):
        raise ValueError("Snapshot source differs from the frozen training run")
    frame = read_features(run / "features.csv")
    frame = frame.loc[frame.cutoff.between(TEST_START, TEST_STOP, inclusive="left")].reset_index(drop=True)
    risk = model.predict_proba(frame[FEATURES])[:, 1]
    ranked = rank(frame, risk)
    for filename, subset in [("scores.csv", ranked), ("model_queue.csv", ranked[ranked["rank"] <= BATCH])]:
        saved = pd.read_csv(model_dir / filename, parse_dates=["cutoff", "deadline"],
                            dtype={"order_id": str}, keep_default_na=False)
        if not saved[KEY + ["rank"]].equals(subset[KEY + ["rank"]].reset_index(drop=True)):
            raise ValueError(f"Key or ranking changed in {filename}")
        np.testing.assert_allclose(saved.risk, subset.risk, atol=SCORE_ATOL, rtol=0)
    days = pd.date_range(TEST_START, TEST_STOP, inclusive="left") + pd.Timedelta(hours=9)
    counts = saved.groupby("cutoff").size()
    if not counts.index.equals(days) or not counts.eq(BATCH).all() or saved.action.str.strip().eq("").any():
        raise ValueError("Expected the complete v1 SQL queue")
    # Keep the input scores and the human action separate from attribution.
    aligned = frame.loc[ranked.index].assign(rank=ranked["rank"], risk=ranked.risk)
    return aligned.merge(saved[KEY + ["action"]], on=KEY, how="left", validate="1:1").reset_index(drop=True)


def explain_batch(model, rows, expected):
    """Explain at most one queue's worth of rows with independently saved scores."""
    if not 1 <= len(rows) <= BATCH or rows.duplicated(["cutoff", "order_id"]).any():
        raise ValueError("Expected 1–100 unique snapshots")
    x = rows[FEATURES]
    parts = contributions(model, x)
    if not parts.index.equals(x.index):
        raise ValueError("Attribution index mismatch")
    np.testing.assert_allclose(parts.score, rows.risk, atol=SCORE_ATOL, rtol=0)
    result = []
    for row, raw in zip(rows.to_dict("records"), parts.to_dict("records"), strict=True):
        cutoff = row["cutoff"].isoformat()
        evidence = "/".join(quote(v, safe="") for v in (expected.run_id, cutoff, row["order_id"]))
        summary = describe({k: row[k] for k in FEATURES}, {k: raw[k] for k in FEATURES}, evidence)
        grouped = sum(f["contribution"] for f in summary["factors"])
        compact = summary["remainder"] + sum(summary[k]["contribution"] for k in
                                              ["increasing", "decreasing"] if summary[k] is not None)
        if max(abs(raw["base_value"] + v - raw["margin"]) for v in (grouped, compact)) > MARGIN_ATOL:
            raise ValueError("Grouped margin mismatch")
        result.append(dict(status="available", version=asdict(expected), cutoff=cutoff,
                           order_id=row["order_id"], deadline=row["deadline"].isoformat(),
                           score=raw["score"], base_value=raw["base_value"], margin=raw["margin"],
                           unit="log_odds", calibrated=False, **summary))
    return result


def synthetic(model, expected):
    # These invented examples have no relationship to actual snapshot identifiers.
    sample = pd.DataFrame([
        [96, 15, 1, 0, 90, 0, 0, 1, 0, 0],
        [72, 255, 1, 1, 70, 48, 120, 1, -.04, 0],
    ], columns=FEATURES, dtype=float)
    sample["order_id"] = ["demo-awaiting-handoff", "demo-in-transit"]
    sample["cutoff"] = pd.Timestamp("2018-04-02 09:00")
    sample["deadline"] = sample.cutoff + pd.to_timedelta(sample.remaining_hours, unit="h")
    sample["risk"] = model.predict_proba(sample[FEATURES])[:, 1]
    demo = Version("synthetic", "invented", "synthetic", expected.schema, expected.model_sha256)
    return explain_batch(model, sample, demo)


def build_cache(run, model_dir, output):
    expected = version(model_dir)
    model = load_model(model_dir, expected)
    frame = candidates(run, model_dir, expected, model)
    output.mkdir(parents=True, exist_ok=False)
    times, totals = [], defaultdict(float)
    max_error = 0.0
    with closing(sqlite3.connect(output / CACHE)) as db, db:
        db.execute("""CREATE TABLE snapshots (
            cutoff TEXT, order_id TEXT, deadline TEXT, rank INTEGER, risk REAL,
            inputs TEXT, action TEXT, explanation TEXT, PRIMARY KEY(cutoff, order_id)
        ) WITHOUT ROWID""")
        for _, day in frame.groupby("cutoff", sort=True):
            started = perf_counter()
            records = explain_batch(model, day.iloc[:BATCH], expected)
            times.append(perf_counter() - started)
            for rec in records:
                total = rec["base_value"]
                for factor in rec["factors"]:
                    totals[factor["feature"]] += abs(factor["contribution"])
                    total += factor["contribution"]
                max_error = max(max_error, abs(total - rec["margin"]))
            params = []
            for i, row in enumerate(day.itertuples(index=False)):
                params.append((row.cutoff.isoformat(), row.order_id, row.deadline.isoformat(), row.rank,
                               row.risk, encode([getattr(row, k) for k in FEATURES]),
                               row.action if i < BATCH else None, encode(records[i]) if i < BATCH else None))
            db.executemany("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?)", params)
    np.testing.assert_array_equal(model.predict_proba(frame[FEATURES])[:, 1], frame.risk)
    n = len(times) * BATCH
    importance = sorted((dict(feature=k, mean_absolute_log_odds=v / n) for k, v in totals.items()),
                        key=lambda r: (-r["mean_absolute_log_odds"], r["feature"]))
    save(output / "examples.json", synthetic(model, expected))
    save(output / "manifest.json", dict(version=asdict(expected), feature_map=FEATURE_MAP,
         transformed_columns=FEATURES, snapshots=len(frame), queued=n, batches=len(times),
         median_batch_seconds=float(np.median(times)), max_margin_error=max_error,
         margin_atol=MARGIN_ATOL, score_atol=SCORE_ATOL, importance=importance,
         cache_sha256=digest(output / CACHE), fixture_sha256=digest(model_dir / "fixture.csv"),
         freeze_sha256=digest(model_dir / "freeze.json"),
         scores_sha256=digest(model_dir / "scores.csv"), queue_sha256=digest(model_dir / "model_queue.csv")))


def unavailable(reason):
    return {"status": "unavailable", "factors": [], "text": fallback(reason)}


def _stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class Lookup:
    """Validate a local cache once per service lifetime. Never recompute queue ranks."""

    def __init__(self, output, model_dir, expected):
        self.model = None
        self.expected = expected
        self.path = output / CACHE
        try:
            inputs = [self.path, output / "manifest.json", Path("uv.lock"),
                      *(model_dir / name for name in ("freeze.json", "candidate.joblib", "fixture.csv",
                                                       "scores.csv", "model_queue.csv"))]
            self.stamps = {path: _stamp(path) for path in inputs}
            manifest = json.loads((output / "manifest.json").read_text())
            if (manifest["version"] != asdict(expected)
                    or digest(model_dir / "freeze.json") != manifest["freeze_sha256"]
                    or digest(self.path) != manifest["cache_sha256"]
                    or digest(model_dir / "fixture.csv") != manifest["fixture_sha256"]
                    or digest(model_dir / "scores.csv") != manifest["scores_sha256"]
                    or digest(model_dir / "model_queue.csv") != manifest["queue_sha256"]):
                return
            self.model = load_model(model_dir, expected)
        except (OSError, ValueError, KeyError, TypeError, AssertionError, ImportError, EOFError):
            return

    def get(self, cutoff: str, order_id: str, sql_reason: str):
        if self.model is None:
            return unavailable(sql_reason)
        try:
            if any(_stamp(p) != stamp for p, stamp in self.stamps.items()):
                return unavailable(sql_reason)
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute("""SELECT deadline, risk, inputs, explanation FROM snapshots
                                    WHERE cutoff=? AND order_id=?""", (cutoff, order_id)).fetchone()
            if row is None:
                return unavailable(sql_reason)
            deadline, risk, inputs, cached = row
            if cached is not None:
                record = json.loads(cached)
                if (record["version"] != asdict(self.expected) or record["order_id"] != order_id
                        or record["cutoff"] != cutoff):
                    return unavailable(sql_reason)
                return record
            frame = pd.DataFrame([json.loads(inputs)], columns=FEATURES, dtype=float)
            frame = frame.assign(order_id=order_id, cutoff=pd.Timestamp(cutoff),
                                 deadline=pd.Timestamp(deadline), risk=risk)
            return explain_batch(self.model, frame, self.expected)[0]
        except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, AssertionError):
            return unavailable(sql_reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    build_cache(args.run, args.model, args.output)
    print(args.output / "manifest.json")


if __name__ == "__main__":
    main()
