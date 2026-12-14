"""Check completed simulation exports and summarise held-out trade-offs."""
import csv
import sys
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from statistics import median

root = Path(sys.argv[1])


def rows(name):
    with (root / (name + ".csv")).open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


manifest, = rows("manifest")
assert (root / "code.sha256").is_file(), "incomplete run"
groups = defaultdict(set)
for row in rows("queue"):
    ids = groups[row["cutoff"], row["strategy"]]
    assert row["order_id"] not in ids and int(row["rank"]) == len(ids) + 1
    assert row["cutoff"] < row["deadline"] and row["reason"] and row["action"]
    ids.add(row["order_id"])
assert all(len(ids) <= 100 for ids in groups.values())
for m in rows("metrics"):
    assert int(m["capacity_slots"]) == int(m["unused_slots"]) + int(m["used_slots"])
    counts = {r["outcome"]: int(r["slots"]) for r in rows("outcomes")
              if (r["strategy"], r["period"]) == (m["strategy"], m["period"])}
    assert sum(counts.values()) == int(m["used_slots"])
    assert counts["confirmed_late"] == int(m["confirmed_late_slots"])
    if m["period"] == "evaluation":
        print(m["strategy"], counts)
print(len(groups), "nonempty daily queues across", manifest["days"], "days")
paired = [r for r in rows("paired") if r["period"] == "evaluation"]
if paired:
    gains = [float(r["lead_gain_hours"]) for r in paired]
    print("Shared late orders", len(gains), "median gain", median(gains),
          "earlier", sum(g > 0 for g in gains), "later", sum(g < 0 for g in gains))
    for name in ("deadline", "milestone"):
        print(name, "median paired hours", median(float(r[name+"_lead_hours"]) for r in paired))
swaps = [r for r in rows("later_due") if r["period"] == "evaluation"]
for name in ("deadline", "milestone"):
    print(name, "strictly later swap pairs", len(swaps), Counter(r[name+"_outcome"] for r in swaps))

# Verify contiguity, completeness and membership beyond the top 100 as well.

expected = defaultdict(set)
for row in rows("features"):
    key = row["cutoff"]
    assert row["order_id"] not in expected[key]
    expected[key].add(row["order_id"])
seen = set()
for key, entries in groupby(rows("ranks"), key=lambda r: (r["cutoff"], r["strategy"])):
    assert key not in seen
    seen.add(key)
    ids = set()
    for rank, row in enumerate(entries, 1):
        assert int(row["rank"]) == rank and row["order_id"] not in ids
        assert (row["order_id"] in groups[key]) == (rank <= 100)
        ids.add(row["order_id"])
    assert ids == expected[key[0]]
assert seen == {(d, s) for d in expected for s in ("deadline", "milestone")}
print("All full rankings match the candidate universe and queue membership.")
