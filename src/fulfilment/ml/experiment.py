"""Offline policy comparison, model selection and single locked temporal evaluation."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from . import rolling
from .benchmark import blends, compare, select
from .data import FEATURES, OBSERVATION_END, TEST_START, TEST_STOP, VALIDATION_START, read_features
from .models import build
from .train import digest, record, save

RAW = Path("data/raw")
ORDERS = RAW / "olist_orders_dataset.csv"
END = pd.Timestamp("2018-08-27")
KEY = ["cutoff", "order_id", "deadline"]


def check_files(hashes):
    for path, expected in hashes.items():
        if digest(Path(path)) != expected:
            raise ValueError(f"File changed: {path}")


def load_source(previous):
    manifest = json.loads((previous / "manifest.json").read_text())
    check_files(manifest["hashes"])
    check_files({RAW / f"olist_{name}_dataset.csv": sha for name, sha in manifest["raw"].items()})
    run = Path("artifacts/simulation") / manifest["simulation"]
    check_files({run / "features.csv": manifest["feature_hash"]})
    frame = read_features(run / "features.csv")
    if frame.cutoff.max() >= TEST_STOP:
        raise ValueError("Expected only pre-test snapshots")
    return manifest, frame


def validation_data(previous, frame, manifest):
    cached = pd.read_csv(previous / "validation.csv", dtype={"order_id": str},
                         parse_dates=["cutoff", "deadline"])
    val = frame.loc[frame.cutoff.between(VALIDATION_START, rolling.STOP, inclusive="left")].reset_index(drop=True)
    if not cached[KEY].equals(val[KEY]):
        raise ValueError("Validation universe mismatch")
    predictions = {k: cached[k].to_numpy() for k in manifest["groups"]}
    events = rolling.load_events(ORDERS)
    labels = rolling.labels_at(events, [*rolling.FOLDS, TEST_START, TEST_STOP])
    return val, predictions, events, labels


def write_tables(out, name, tables):
    for suffix, table in zip(["", "-weekly", "-unseen"], tables):
        if not table.empty:
            table.to_csv(out / f"{name}{suffix}.csv", index=False)


def policies(previous, out):
    manifest, frame = load_source(previous)
    val, pred, _, labels = validation_data(previous, frame, manifest)
    tables = compare(val, pred, labels[TEST_STOP])
    old = json.loads((previous / "results.json").read_text())["primary"]
    daily = tables[0].query("policy == 'daily'").set_index("strategy")
    for strategy, metrics in old.items():
        for name, value in metrics.items():
            if daily.loc[strategy, name] != value:
                raise ValueError(f"Daily replay mismatch: {strategy} {name}")
    out.mkdir(parents=True)
    write_tables(out, "policies", tables)
    print(tables[0].query("strategy in ['base','deadline_first']").to_string(index=False))


def calibration(predictions, target):
    known = target.notna().to_numpy()
    return {name: float(np.mean((scores[known] - target.to_numpy()[known]) ** 2))
            for name, scores in predictions.items() if name in ("base", "tuned", "tuned_calibrated")}


def validate(previous, out, tracking):
    from .challengers import fit_scores

    manifest, frame = load_source(previous)
    val, pred, events, labels = validation_data(previous, frame, manifest)
    receipts = events.set_index("order_id").received_at
    metadata, blocks = [], []
    for start in rolling.FOLDS:
        train, y, block = rolling.split(frame, labels[start], start)
        inputs = train.assign(received_at=train.order_id.map(receipts))
        began = perf_counter()
        scores, details = fit_scores(inputs, y, block, manifest["settings"], manifest["seed"])
        blocks.append(pd.DataFrame(scores, index=block.index))
        metadata.append(dict(start=str(start.date()), seconds=perf_counter() - began, details=details))
        print("Fitted", start.date(), flush=True)
    extra = pd.concat(blocks)
    if not frame.loc[extra.index, KEY].reset_index(drop=True).equals(val[KEY]):
        raise ValueError("Challenger score alignment")
    pred.update({k: extra[k].to_numpy() for k in extra})
    pred.update(blends(val, pred))
    tables = compare(val, pred, labels[TEST_STOP])
    choices = select(tables[0])
    out.mkdir(parents=True)
    write_tables(out, "validation", tables)
    write_tables(out, "sensitivity", compare(val, pred, labels[TEST_START]))
    val[KEY].assign(**pred).to_csv(out / "scores.csv", index=False, float_format="%.17g")
    brier = calibration(pred, val.order_id.map(labels[TEST_STOP]))
    runs = {}
    if tracking:
        for name in [*extra, "hybrid", "ensemble"]:
            row = tables[0].query("strategy == @name and policy == 'daily'").iloc[0]
            runs[name] = record("advanced-" + name, dict(mode="validation", seed=manifest["seed"],
                source=manifest["source"], strategy=name, stop=str(rolling.STOP.date())),
                row.drop(["strategy", "policy"]).to_dict(), [], True)
    save(out / "selection.json", dict(choices=choices, folds=metadata, tracking=runs, brier=brier,
         previous=str(previous), hashes={str(p): digest(p) for p in
         [previous / "manifest.json", out / "validation.csv", out / "scores.csv",
          *implementation_files()]}))
    print(choices, brier)


def implementation_files():
    return [Path("uv.lock"), rolling.SQL, *sorted(Path("src/fulfilment/ml").glob("*.py"))]


def events_before(stop, boundary):
    names = {"order_purchase_timestamp": "purchased_at", "order_delivered_carrier_date": "handoff_at",
             "order_delivered_customer_date": "received_at", "order_estimated_delivery_date": "deadline"}
    data = pd.read_csv(ORDERS, usecols=["order_id", *names], dtype={"order_id": str},
                       parse_dates=list(names)).rename(columns=names)
    data = data.loc[data.purchased_at.lt(stop)].copy()
    data["deadline"] = data.deadline.dt.normalize() + pd.Timedelta(days=1)
    for col in ["handoff_at", "received_at"]:
        data.loc[data[col].ge(boundary), col] = pd.NaT
    return data


def enrich(frame, events):
    from .geography import geography
    from .routes import route_features

    history = events.merge(geography(RAW, events.order_id), on="order_id", validate="1:1", how="left")
    location = history.set_index("order_id")[["route", *rolling.GEO]]
    joined = frame.join(location, on="order_id", validate="m:1")
    if joined[rolling.GEO].isna().any().any():
        raise ValueError("Incomplete static lookup")
    return joined.join(route_features(joined, history))


def lock(out):
    from .challengers import fit_models

    selection = json.loads((out / "selection.json").read_text())
    check_files(selection["hashes"])
    if select(pd.read_csv(out / "validation.csv")) != selection["choices"]:
        raise ValueError("Selection no longer matches validation")
    manifest, frame = load_source(Path(selection["previous"]))
    events = events_before(TEST_STOP, TEST_STOP)
    labels = rolling.labels_at(events, [TEST_STOP])[TEST_STOP]
    train = frame.loc[frame.order_id.isin(labels.index)].copy()
    train["received_at"] = train.order_id.map(events.set_index("order_id").received_at)
    if not (train.received_at.gt(train.cutoff) & train.received_at.lt(TEST_STOP)).all():
        raise ValueError("Invalid label maturity")
    y = train.order_id.map(labels).astype(int)
    strategy = selection["choices"]["challenger"]["strategy"]
    groups = {"base": FEATURES}
    if strategy in manifest["groups"] and strategy != "base":
        groups[strategy] = manifest["groups"][strategy]
        train = enrich(train, events)
    params = {k: v for k, v in manifest["settings"].items() if k not in ("family", "weighted")}
    bundle = {}
    fit_seconds = {}
    for name, cols in groups.items():
        began = perf_counter()
        bundle[name] = build("xgboost", params, manifest["seed"], 4).fit(train[cols], y)
        fit_seconds[name] = perf_counter() - began
    details = {}
    if strategy not in {*groups, "hybrid"}:
        bundle["advanced"], details = fit_models(train, y, manifest["settings"], manifest["seed"])
    model_path = out / "locked.joblib"
    if model_path.exists() or (out / "lock.json").exists():
        raise FileExistsError("Already frozen")
    joblib.dump(bundle, model_path)
    files = [model_path, out / "selection.json", *implementation_files()]
    save(out / "lock.json", dict(fit_seconds=fit_seconds, choices=selection["choices"], groups=groups, advanced=details,
         train_rows=len(train), train_orders=train.order_id.nunique(), seed=manifest["seed"],
         test_start=str(TEST_STOP.date()), test_stop=str(END.date()), observation_end=str(OBSERVATION_END),
         source=manifest["source"], simulation=manifest["simulation"], raw=manifest["raw"],
         trained_through_exclusive=str(TEST_STOP), hashes={str(p): digest(p) for p in files}))
    (out / "lock.sha256").write_text(digest(out / "lock.json") + "\n")
    print("Frozen", strategy, len(train), "rows")


def evaluate(out):
    from .snapshots import build_snapshots

    check_files({out / "lock.json": (out / "lock.sha256").read_text().strip()})
    frozen = json.loads((out / "lock.json").read_text())
    check_files(frozen["hashes"])
    check_files({RAW / f"olist_{name}_dataset.csv": sha for name, sha in frozen["raw"].items()})
    selection = json.loads((out / "selection.json").read_text())
    check_files(selection["hashes"])
    _, past = load_source(Path(selection["previous"]))
    if frozen["choices"] != selection["choices"] or (out / "heldout.csv").exists():
        raise ValueError("Changed choices or previously evaluated")
    if (frozen["test_start"] != str(TEST_STOP.date()) or frozen["test_stop"] != str(END.date())
            or frozen["observation_end"] != str(OBSERVATION_END)):
        raise ValueError("Locked dates differ")
    bundle = joblib.load(out / "locked.joblib")
    events = events_before(END, END)
    frame = build_snapshots(RAW, TEST_STOP, END)
    mornings = pd.date_range(TEST_STOP, END, inclusive="left") + pd.Timedelta(hours=9)
    daily = frame.groupby("cutoff").size()
    if not daily.index.equals(mornings) or daily.min() < 100 or len(frame) != 110777:
        raise ValueError("Unexpected holdout coverage")
    if len(frozen["groups"]) > 1:
        frame = enrich(frame, events)
    eligible_labels = rolling.labels_at(events_before(TEST_STOP, TEST_STOP), [TEST_STOP])[TEST_STOP]
    fit_ids = pd.Index(past.order_id.unique()).intersection(eligible_labels.index)
    if len(fit_ids) != frozen["train_orders"] or frame.order_id.isin(fit_ids).any():
        raise ValueError("Fit/test order overlap")
    pred, inference_seconds = {}, {}
    for name, cols in frozen["groups"].items():
        began = perf_counter()
        pred[name] = bundle[name].predict_proba(frame[cols])[:, 1]
        inference_seconds[name] = perf_counter() - began
    choice = frozen["choices"]["challenger"]["strategy"]
    if "advanced" in bundle:
        from .challengers import predict_scores
        pred.update(predict_scores(bundle["advanced"], frame))
    if choice == "ensemble":
        pred.update(blends(frame, pred))
    elif choice == "hybrid":
        pred["hybrid"] = pred["base"] - frame.remaining_hours.to_numpy() / 48
    pred = {k: pred[k] for k in dict.fromkeys(["base", choice])}
    unseen = pd.Index(frame.order_id.unique()).difference(past.order_id.unique())
    # Only now adjudicate outcomes. Cancelled/unavailable receipts are contradictory.
    boundary = OBSERVATION_END + pd.Timedelta(seconds=1)
    labels = rolling.labels_at(events_before(END, boundary), [boundary])[boundary]
    status = pd.read_csv(ORDERS, usecols=["order_id", "order_status"], dtype=str)
    invalid = status.loc[status.order_status.isin(["canceled", "unavailable"]), "order_id"]
    labels = labels.loc[~labels.index.isin(invalid)]
    keep = {"daily", *(v["policy"] for v in frozen["choices"].values())}
    tables = compare(frame, pred, labels, unseen, keep)
    write_tables(out, "heldout", tables)
    save(out / "evaluation.json", dict(inference_seconds=inference_seconds, lock=digest(out / "lock.json"), days=len(daily),
         snapshots=len(frame), orders=frame.order_id.nunique(), unseen=len(unseen),
         late=int(labels.reindex(frame.order_id.unique()).eq(1).sum()),
         unknown=int(labels.reindex(frame.order_id.unique()).isna().sum()),
         hashes={p.name: digest(p) for p in out.glob("heldout*.csv")}))
    print(tables[0].to_string(index=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["policies", "validate", "lock", "evaluate"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, default=Path("artifacts/ml/rolling-final"))
    parser.add_argument("--no-tracking", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=4):
        if args.stage == "policies":
            policies(args.previous, args.output)
        elif args.stage == "validate":
            validate(args.previous, args.output, not args.no_tracking)
        elif args.stage == "lock":
            lock(args.output)
        else:
            evaluate(args.output)


if __name__ == "__main__":
    main()
