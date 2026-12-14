"""Independently reconcile the published deadline controls without loading models."""
import argparse
import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
from statistics import median


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(orders, mornings, end):
    """Use direct ISO timestamp comparisons and a daily scan of eligible orders."""
    by_day = {day: [] for day in mornings}
    outcomes, deadlines = {}, {}
    for row in orders:
        purchase = row["order_purchase_timestamp"]
        receipt = row["order_delivered_customer_date"]
        promise = row["order_estimated_delivery_date"]
        if not purchase or not promise or purchase > mornings[-1] or promise[:10] < mornings[0][:10]:
            continue
        order = row["order_id"]
        deadline = datetime.fromisoformat(promise[:10]) + timedelta(days=1)
        handoff = row["order_delivered_carrier_date"]
        known = (purchase <= receipt <= end and not receipt < handoff <= end
                 and row["order_status"] not in {"canceled", "unavailable"})
        for day in mornings:
            if purchase <= day and day[:10] <= promise[:10] and (not receipt or receipt > day):
                by_day[day].append(order)
                outcomes[order] = datetime.fromisoformat(receipt) >= deadline if known else None
                deadlines[order] = deadline
    results = {}
    for policy in ["daily", "once"]:
        seen, warnings = set(), []
        used = late = unknown = 0
        for day, ids in by_day.items():
            eligible = [key for key in ids if policy == "daily" or key not in seen]
            for key in sorted(eligible, key=lambda k: (deadlines[k], k))[:100]:
                used += 1
                unknown += outcomes[key] is None
                if outcomes[key]:
                    late += 1
                    if key not in seen:
                        warnings.append((deadlines[key] - datetime.fromisoformat(day)).total_seconds() / 3600)
                seen.add(key)
        results[policy] = dict(used=used, unique_late=len(warnings), late_slots=late,
                               repeats=used - len(seen), unknown_slots=unknown,
                               median_hours=median(warnings) if warnings else None)
    totals = dict(orders=len(outcomes), snapshots=sum(map(len, by_day.values())),
                  late=sum(v is True for v in outcomes.values()), unknown=sum(v is None for v in outcomes.values()))
    return results, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    evaluation = json.loads((out / "evaluation.json").read_text())
    lock = json.loads((out / "lock.json").read_text())
    source = Path("data/raw/olist_orders_dataset.csv")
    if sha(source) != lock["raw"]["orders"] or sha(out / "lock.json") != evaluation["lock"]:
        raise ValueError("Benchmark inputs differ")
    for name, expected in evaluation["hashes"].items():
        if sha(out / name) != expected:
            raise ValueError(f"Changed result file {name}")
    start, stop = (datetime.fromisoformat(lock[key]) for key in ["test_start", "test_stop"])
    mornings = [str(start + timedelta(days=i, hours=9)) for i in range((stop - start).days)]
    controls, counts = replay(rows(source), mornings, lock["observation_end"])
    if any(evaluation[k] != v for k, v in counts.items()):
        raise ValueError("Candidate counts differ")
    weekly = list(rows(out / "heldout-weekly.csv"))
    matched = set()
    for result in rows(out / "heldout.csv"):
        catches = sum(int(w["first_late"]) for w in weekly if w["strategy"] == result["strategy"]
                      and w["policy"] == result["policy"])
        if catches != int(result["unique_late"]):
            raise ValueError("Weekly catches disagree")
        if result["strategy"] == "deadline_first" and result["policy"] in controls:
            matched.add(result["policy"])
            if any(float(result[k]) != v for k, v in controls[result["policy"]].items()):
                raise ValueError("Deadline replay differs")
    if matched != set(controls):
        raise ValueError("Missing deadline controls")
    print(json.dumps(dict(coverage=counts, controls=controls), indent=2))


if __name__ == "__main__":
    main()
