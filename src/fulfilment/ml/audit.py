"""Reconstruct the frozen v1 evaluation for retrospective error analysis."""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from .data import OBSERVATION_END, TEST_START, TEST_STOP, VALIDATION_START
from .metrics import rank

KEY = ["cutoff", "order_id", "deadline"]
MORNINGS = pd.date_range(TEST_START, TEST_STOP, inclusive="left") + pd.Timedelta(hours=9)


def check_queue(frame, strategy, export, totals):
    selected = frame.loc[frame[f"{strategy}_selected"]]
    if not selected.groupby("cutoff").size().reindex(MORNINGS).eq(100).all():
        raise ValueError(f"Incomplete daily queue for {strategy}")
    if not selected.set_index(KEY).index.sort_values().equals(export.set_index(KEY).index.sort_values()):
        raise ValueError(f"Queue membership mismatch for {strategy}")
    late = selected.loc[selected.outcome == "late"].sort_values("cutoff")
    first = late.drop_duplicates("order_id")
    observed = {
        "used_slots": len(selected),
        "repeat_slots": selected.order_id.duplicated().sum(),
        "known_outcome_slots": selected.outcome.ne("unknown").sum(),
        "confirmed_late_slots": len(late),
        "unique_confirmed_late_orders": len(first),
        "median_first_alert_hours": (first.deadline - first.cutoff).median() / pd.Timedelta(hours=1),
    }
    for name, value in observed.items():
        if totals[name] != value:
            raise ValueError(f"SQL mismatch for {strategy} {name}")


def reconstruct(run, model, labels):
    frozen = json.loads((model / "freeze.json").read_text())
    manifest = pd.read_csv(run / "manifest.csv").iloc[0]
    if (frozen["simulation"] != run.name or frozen["source"] != manifest.fingerprint
            or frozen["mode"] != "train" or manifest.capacity != 100 or manifest.reentry != "daily"
            or pd.Timestamp(manifest.observation_end) != OBSERVATION_END
            or pd.Timestamp(frozen["validation_end"]) != TEST_START
            or pd.Timestamp(frozen["test_end"]) != TEST_STOP):
        raise ValueError("Expected a matching Phase 4 simulation and model")
    features = run / "features.csv"
    for path, field in [(features, "feature_hash"), (labels, "label_hash")]:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != frozen[field]:
                raise ValueError(f"Frozen input mismatch for {field}")

    def read(path, columns):
        return pd.read_csv(path, usecols=KEY + columns, dtype={"order_id": str},
                           parse_dates=["cutoff", "deadline"], keep_default_na=False)

    candidates = read(features, ["milestone", "seller_count"])
    frame = candidates.loc[candidates.cutoff.between(TEST_START, TEST_STOP, inclusive="left")].copy()
    if not frame.cutoff.isin(MORNINGS).all():
        raise ValueError("Unexpected morning cutoff")
    scores = read(model / "scores.csv", ["risk", "rank"])
    frame = frame.merge(scores, on=KEY, how="outer", validate="1:1", indicator=True)
    if not frame.pop("_merge").eq("both").all():
        raise ValueError("Scored universe differs from simulation")
    ranked = rank(frame, frame.risk.to_numpy())
    if not ranked["rank"].eq(frame["rank"].reindex(ranked.index)).all():
        raise ValueError("Model rank mismatch")
    frame = frame.sort_values(["cutoff", "deadline", "order_id"])
    frame["deadline_selected"] = frame.groupby("cutoff").cumcount() < 100
    frame["model_selected"] = frame["rank"] <= 100

    receipts = pd.read_csv(labels, dtype={"order_id": str}, parse_dates=["received_at"])
    received = frame.order_id.map(receipts.set_index("order_id").received_at)
    if received.le(frame.cutoff).any() or received.gt(OBSERVATION_END).any():
        raise ValueError("Receipt outside evaluation label window")
    frame["outcome"] = "unknown"
    frame.loc[received.lt(frame.deadline), "outcome"] = "on_time"
    frame.loc[received.ge(frame.deadline), "outcome"] = "late"

    totals = pd.read_csv(model / "comparison.csv").query("period == 'evaluation'").set_index("strategy")
    baseline = read(run / "queue.csv", ["strategy"])
    baseline = baseline.loc[baseline.strategy.eq("deadline") & baseline.cutoff.isin(MORNINGS)]
    check_queue(frame, "deadline", baseline, totals.loc["deadline"])
    check_queue(frame, "model", read(model / "model_queue.csv", []), totals.loc["model"])
    return frame.drop(columns=["risk", "rank"])


def unknown_repeats(path, slots):
    """Decompose repeats using retrospective SQL categories kept outside ranking."""
    rows = pd.read_csv(path)
    unknown = rows.loc[rows.period.eq("evaluation") &
                       ~rows.outcome.isin(["confirmed_late", "confirmed_on_time"])]
    result = {}
    for strategy, counts in slots.items():
        group = unknown.loc[unknown.strategy.eq(strategy)].set_index("outcome")
        repeats = group.slots - group.unique_orders
        if (not group.index.is_unique or repeats.lt(0).any() or group.unique_orders.sum() != counts["first"]["unknown"]
                or repeats.sum() != counts["repeat"]["unknown"]):
            raise ValueError(f"Unknown outcomes disagree with SQL for {strategy}")
        result[strategy] = repeats.to_dict()
    return result


def validation_maturity(features):
    """Count promises that cannot yet be confirmed late at each label boundary."""
    dates = pd.read_csv(features, usecols=["cutoff", "deadline"], parse_dates=["cutoff", "deadline"])
    folds = []
    for start in pd.date_range(VALIDATION_START, periods=3, freq="28D"):
        stop = start + pd.Timedelta(days=28)
        deadlines = dates.loc[dates.cutoff.between(start, stop, inclusive="left"), "deadline"]
        folds.append({
            "start": str(start.date()), "stop_exclusive": str(stop.date()),
            "snapshots": len(deadlines),
            "deadline_at_or_after_april_2": int(deadlines.ge(TEST_START).sum()),
            "deadline_at_or_after_july_2": int(deadlines.ge(TEST_STOP).sum()),
        })
    return folds


def main():
    from .diagnostics import diagnose

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("--labels", type=Path, default=Path("artifacts/ml/labels.csv"))
    args = parser.parse_args()
    frame = reconstruct(args.run, args.model, args.labels)
    report = diagnose(frame)
    report["unknown_repeat_reasons"] = unknown_repeats(args.model / "outcomes.csv", report["slots"])
    report["validation_maturity"] = validation_maturity(args.run / "features.csv")
    report.update(simulation=args.run.name, snapshots=len(frame), orders=frame.order_id.nunique())
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
