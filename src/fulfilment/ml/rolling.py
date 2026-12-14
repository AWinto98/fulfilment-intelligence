"""Expanding, as-of model fits on the frozen pre-April candidate population."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from .data import FEATURES, VALIDATION_START, TEST_START, TEST_STOP, read_features
from .metrics import rank
from .models import build
from .train import digest, record, save

FOLDS = pd.date_range(VALIDATION_START, periods=3, freq="28D")
SPAN = pd.Timedelta(days=28)
STOP = FOLDS[-1] + SPAN
SQL = Path("sql/07_modelling/rolling_labels.sql")
GEO = ["distance_known", "distance_km", "route_known", "interstate"]


def load_events(path):
    names = {"order_purchase_timestamp": "purchased_at", "order_delivered_carrier_date": "handoff_at",
             "order_delivered_customer_date": "received_at", "order_estimated_delivery_date": "deadline"}
    events = pd.read_csv(path, usecols=["order_id", *names], dtype={"order_id": str},
                         parse_dates=list(names)).rename(columns=names)
    events = events.loc[events.purchased_at < STOP].copy()
    events["deadline"] = events.deadline.dt.normalize() + pd.Timedelta(days=1)
    for name in ["received_at", "handoff_at"]:
        events.loc[events[name] >= TEST_STOP, name] = pd.NaT
    if events.order_id.duplicated().any() or events.order_id.isna().any():
        raise ValueError("Expected unique order events")
    return events


def labels_at(events, boundaries):
    # The same SQL works with timestamp columns or ISO wall-time strings.
    source = events[["order_id", "purchased_at", "received_at", "handoff_at", "deadline"]].copy()
    for col in source.columns[1:]:
        source[col] = source[col].dt.strftime("%Y-%m-%d %H:%M:%S")
    with closing(sqlite3.connect(":memory:")) as db:
        source.to_sql("events", db, index=False)
        pd.DataFrame({"boundary": [str(t) for t in boundaries]}).to_sql("boundaries", db, index=False)
        labels = pd.read_sql_query(SQL.read_text(), db, parse_dates=["boundary"])
    return {t: labels.loc[labels.boundary == t].set_index("order_id").target for t in boundaries}


def inputs(run, raw, profile, frozen):
    from .geography import geography
    from .routes import route_features

    hashes = {s: digest(raw / f"olist_{s}_dataset.csv")
              for s in ["orders", "order_items", "sellers", "customers", "geolocation"]}
    if (profile["fingerprint"] != frozen["source"] or run.name != frozen["simulation"]
            or digest(run / "features.csv") != frozen["feature_hash"]
            or frozen["mode"] != "train" or frozen["schema"] != FEATURES
            or any(hashes[k] != profile["files"][k]["sha256"] for k in ["orders", "order_items", "sellers"])):
        raise ValueError("Expected frozen v1 inputs and matching original profile")
    frame = read_features(run / "features.csv")
    frame = frame.loc[frame.cutoff < STOP].reset_index(drop=True)
    events = load_events(raw / "olist_orders_dataset.csv")
    geo = geography(raw, events.order_id)
    events = events.merge(geo, on="order_id", validate="1:1", how="left")
    if events[GEO].isna().any().any():
        raise ValueError("Incomplete geography")
    lookup = events.set_index("order_id")
    frame = frame.join(lookup[["route", *GEO]], on="order_id", validate="m:1")
    receipts = frame.order_id.map(lookup.received_at)
    if (not frame.deadline.eq(frame.order_id.map(lookup.deadline)).all()
            or receipts.le(frame.cutoff).any()):
        raise ValueError("Event history inconsistent with snapshots")
    history = events[["order_id", "route", "purchased_at", "handoff_at", "received_at", "deadline"]].copy()
    for col in ["received_at", "handoff_at"]:
        history.loc[history[col] >= STOP, col] = pd.NaT
    additions = route_features(frame, history)
    if not additions.index.equals(frame.index):
        raise ValueError("Route features misaligned")
    return frame.join(additions), labels_at(events, [*FOLDS, TEST_START, TEST_STOP]), hashes


def split(frame, labels, start):
    val = frame.loc[frame.cutoff.between(start, start + SPAN, inclusive="left")]
    expected = pd.date_range(start, periods=28) + pd.Timedelta(hours=9)
    daily = val.groupby("cutoff").size()
    if not daily.index.equals(expected) or daily.min() < 100:
        raise ValueError("Expected 28 complete mornings with capacity")
    train = frame.loc[(frame.cutoff < start) & frame.order_id.isin(labels.index)]
    if train.order_id.isin(val.order_id).any():
        raise ValueError("Training order in future candidates")
    return train, train.order_id.map(labels).astype(int), val


def score_folds(frame, labels, groups, frozen):
    settings = dict(frozen["selected"]["settings"])
    if settings.pop("family") != "xgboost" or settings.pop("weighted"):
        raise ValueError("Expected unweighted Phase 4 XGBoost settings")
    predictions, sizes = [], []
    for start in FOLDS:
        train, y, val = split(frame, labels[start], start)
        sizes.append(dict(start=str(start.date()), training_rows=len(train),
                          training_orders=train.order_id.nunique(), validation_rows=len(val)))
        block = val[["cutoff", "order_id", "deadline"]].copy()
        for name, cols in groups.items():
            model = build("xgboost", settings, frozen["seed"], 4)
            model.fit(train[cols], y)
            block[name] = model.predict_proba(val[cols])[:, 1]
        predictions.append(block)
    return pd.concat(predictions, ignore_index=True), sizes


def summary(queue, labels, reference):
    target = queue.order_id.map(labels)
    late = queue.loc[target.eq(1)].sort_values("cutoff").drop_duplicates("order_id").set_index("order_id")
    warning = (late.deadline - late.cutoff).dt.total_seconds() / 3600
    paired = (warning - reference).dropna()
    metrics = dict(unique_late=len(late), late_slots=int(target.eq(1).sum()),
                   unknown_slots=int(target.isna().sum()), repeats=int(queue.order_id.duplicated().sum()),
                   used=len(queue), median_hours=float(warning.median()) if len(warning) else None,
                   shared=len(paired), earlier=int((paired > 0).sum()), later=int((paired < 0).sum()),
                   paired_median_hours=float(paired.median()) if len(paired) else None)
    return metrics, warning


def compare(scores, labels, groups):
    results = {}
    for name in ["deadline_first", *groups]:
        risk = np.zeros(len(scores)) if name == "deadline_first" else scores[name].to_numpy()
        ranked = rank(scores, risk)
        queue = ranked.loc[ranked["rank"] <= 100]
        if name == "deadline_first":
            _, reference = summary(queue, labels, pd.Series(dtype=float))
        metrics, _ = summary(queue, labels, reference)
        results[name] = metrics
    return results


def verify_baseline(scores, path):
    keys = ["cutoff", "order_id", "deadline"]
    exported = pd.read_csv(path, usecols=[*keys, "strategy", "rank"], dtype={"order_id": str},
                           parse_dates=["cutoff", "deadline"])
    expected = exported.loc[exported.strategy.eq("deadline") &
                            exported.cutoff.between(VALIDATION_START, STOP, inclusive="left")]
    rebuilt = rank(scores, np.zeros(len(scores)))
    actual = rebuilt.loc[rebuilt["rank"] <= 100]
    if not actual.set_index(keys)["rank"].sort_index().equals(expected.set_index(keys)["rank"].sort_index()):
        raise ValueError("Rolling deadline ranking differs from PostgreSQL queue")


def main():
    from .routes import ROUTE_FEATURES, TRANSIT_FEATURES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", type=Path, default=Path("artifacts/ml/v1"))
    parser.add_argument("--no-tracking", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    frozen = json.loads((args.model / "freeze.json").read_text())
    frame, labels, hashes = inputs(args.run, Path("data/raw"),
                                    json.loads(Path("data/processed/profile.json").read_text()), frozen)
    groups = dict(base=FEATURES, geography=FEATURES + GEO, route_history=FEATURES + ROUTE_FEATURES,
                  relative_transit=FEATURES + TRANSIT_FEATURES,
                  combined=FEATURES + GEO + ROUTE_FEATURES + TRANSIT_FEATURES)
    with threadpool_limits(limits=4):
        scores, sizes = score_folds(frame, labels, groups, frozen)
    verify_baseline(scores, args.run / "queue.csv")
    validation = frame.loc[frame.cutoff >= VALIDATION_START]
    coverage = {name: int(validation[name].sum()) for name in
                ["route_known", "distance_known", "route_transit_uses_route", "handed_off"]}
    result = compare(scores, labels[TEST_STOP], groups)
    sensitivity = compare(scores, labels[TEST_START], groups)
    args.output.mkdir(parents=True)
    scores.to_csv(args.output / "validation.csv", index=False, float_format="%.17g")
    save(args.output / "results.json", dict(primary=result, april_sensitivity=sensitivity, folds=sizes, coverage=coverage))
    metadata = dict(source=frozen["source"], simulation=args.run.name, seed=frozen["seed"],
                    label_stop=str(TEST_STOP.date()), validation_stop=str(STOP.date()), mode="rolling")
    tracking = {}
    if not args.no_tracking:
        for name, cols in groups.items():
            tracking[name] = record("rolling-" + name, dict(**metadata, predictors=",".join(cols)),
                                    result[name], [], True)
    files = [SQL, Path("uv.lock"), args.run / "queue.csv", args.output / "results.json", args.model / "freeze.json", args.output / "validation.csv",
             *sorted(Path("src/fulfilment/ml").glob("*.py"))]
    save(args.output / "manifest.json", dict(**metadata, raw=hashes, groups=groups, tracking=tracking,
         settings=frozen["selected"]["settings"], feature_hash=frozen["feature_hash"],
         hashes={str(p): digest(p) for p in files}))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
