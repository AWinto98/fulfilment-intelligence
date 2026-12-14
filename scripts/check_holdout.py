#!/usr/bin/env python3
"""Offline aggregate coverage check; does not rank, train, or inspect labels.

Eligibility matches sql/03_snapshots/snapshot.sql. Follow-up is measured from
the exclusive promise deadline, and does not imply a known delivery outcome.
"""

import argparse
import csv
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path


STAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2} ([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$")
DAY = timedelta(days=1)


def parse_timestamp(value):
    """Match staging.parse_timestamp: malformed or absent values become NULL."""
    if not STAMP.fullmatch(value or ""):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def coverage(path, start, stop, observation_end, capacity=100, followup_days=30):
    if stop <= start:
        raise ValueError("stop must be after start (stop is exclusive)")
    if capacity < 1 or followup_days < 0:
        raise ValueError("capacity must be positive and followup days nonnegative")
    if observation_end.tzinfo is not None:
        raise ValueError("observation end must be naive dataset wall time")
    if datetime.combine(stop - DAY, time(9)) > observation_end:
        raise ValueError("morning cutoffs must not exceed the observation end")
    days = [start + timedelta(days=i) for i in range((stop - start).days)]
    counts = dict.fromkeys(days, 0)
    mature = dict.fromkeys(days, 0)
    weeks = {}
    for day in days:
        monday = day - timedelta(days=day.weekday())
        weeks.setdefault(monday, {"days": [], "ids": set(), "mature_ids": set(), "deadlines": []})["days"].append(day)
    seen = set()
    candidate_ids = set()
    mature_ids = set()
    purchase_max = None
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        required = {"order_id", "order_purchase_timestamp", "order_estimated_delivery_date", "order_delivered_customer_date"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("orders CSV is missing required columns")
        for row in reader:
            identifier = row["order_id"]
            if not identifier or not identifier.strip() or identifier in seen:
                raise ValueError("order IDs must be nonempty and unique")
            seen.add(identifier)
            purchased = parse_timestamp(row["order_purchase_timestamp"])
            promised = parse_timestamp(row["order_estimated_delivery_date"])
            delivered = parse_timestamp(row["order_delivered_customer_date"])
            if purchased is not None:
                purchase_max = max(purchase_max or purchased, purchased)
            if purchased is None or promised is None:
                continue
            deadline = datetime.combine(promised.date() + DAY, time())
            sufficient = deadline + timedelta(days=followup_days) <= observation_end
            first = max(start, purchased.date())
            last = min(stop - DAY, promised.date())
            if delivered is not None:
                last = min(last, delivered.date())
            day = first
            touched_weeks = set()
            while day <= last:
                cutoff = datetime.combine(day, time(9))
                if purchased <= cutoff and (delivered is None or delivered > cutoff):
                    counts[day] += 1
                    mature[day] += sufficient
                    candidate_ids.add(identifier)
                    if sufficient:
                        mature_ids.add(identifier)
                    monday = day - timedelta(days=day.weekday())
                    week = weeks[monday]
                    week["ids"].add(identifier)
                    if sufficient:
                        week["mature_ids"].add(identifier)
                    if monday not in touched_weeks:
                        week["deadlines"].append(deadline)
                        touched_weeks.add(monday)
                day += DAY
    weekly = []
    for monday, week in sorted(weeks.items()):
        week_days = week["days"]
        weekly.append({
            "week_start": monday.isoformat(),
            "first_morning": week_days[0].isoformat(),
            "last_morning": week_days[-1].isoformat(),
            "mornings": len(week_days),
            "candidate_slots": sum(counts[d] for d in week_days),
            "distinct_candidates": len(week["ids"]),
            "min_daily_candidates": min(counts[d] for d in week_days),
            "max_daily_candidates": max(counts[d] for d in week_days),
            "days_at_capacity": sum(counts[d] >= capacity for d in week_days),
            "followup_candidate_slots": sum(mature[d] for d in week_days),
            "followup_distinct_candidates": len(week["mature_ids"]),
            "followup_days_at_capacity": sum(mature[d] >= capacity for d in week_days),
            "minimum_deadline_followup_days": round(min((observation_end - deadline).total_seconds() / 86400 for deadline in week["deadlines"]), 6) if week["deadlines"] else None,
        })
    return {
        "source_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "source_rows": len(seen),
        "latest_purchase": purchase_max.isoformat(sep=" ") if purchase_max else None,
        "start_inclusive": start.isoformat(), "stop_exclusive": stop.isoformat(),
        "cutoff_wall_time": "09:00:00", "observation_end": observation_end.isoformat(sep=" "),
        "capacity": capacity, "followup_days_after_exclusive_deadline": followup_days,
        "mornings": len(days), "candidate_slots": sum(counts.values()),
        "distinct_candidates": len(candidate_ids),
        "days_at_capacity": sum(n >= capacity for n in counts.values()),
        "followup_candidate_slots": sum(mature.values()),
        "followup_distinct_candidates": len(mature_ids),
        "followup_days_at_capacity": sum(n >= capacity for n in mature.values()),
        "weekly": weekly,
        "caveat": "Coverage only. A follow-up buffer does not establish observed outcomes or an untouched holdout; no strategies, labels or model scores evaluated. Candidate slots include daily re-entry.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("orders_csv", type=Path)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2018, 7, 2))
    parser.add_argument("--stop", type=date.fromisoformat, default=date(2018, 11, 1))
    parser.add_argument("--observation-end", type=datetime.fromisoformat, default=datetime(2018, 10, 31, 23, 59, 59))
    parser.add_argument("--capacity", type=int, default=100)
    parser.add_argument("--followup-days", type=int, default=30)
    args = parser.parse_args()
    try:
        result = coverage(args.orders_csv, args.start, args.stop, args.observation_end, args.capacity, args.followup_days)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
