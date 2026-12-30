"""Small deterministic Phase 04 exports that exercise purging and the queue cap."""

import csv
import hashlib
from io import StringIO
from pathlib import Path

import pandas as pd


def _csv(header, rows):
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue()


def synthetic_exports() -> tuple[str, str]:
    features, labels = [], []
    for week, start in enumerate(("2017-12-12", "2018-01-02", "2018-04-03")):
        cutoff = pd.Timestamp(start) + pd.Timedelta(hours=9)
        for index in range(135):
            order = f"synthetic-{week}-{index:03d}"
            late = index % 5 < 2
            lead = 36 + index % 7 * 12
            deadline = cutoff + pd.Timedelta(hours=lead)
            if index % 17:
                received = deadline + pd.Timedelta(hours=12 if late else -6)
                labels.append((order, received))
            oldest = cutoff - pd.Timedelta(hours=2 + index % 23)
            handoff = oldest if index % (4 if late else 11) else ""
            snapshots = 2 if index % 7 == 0 else 1
            for day in range(snapshots):
                morning = cutoff + pd.Timedelta(days=day)
                features.append((
                    morning, order, deadline, 20 + index % 34 + 24 * day, lead - 24 * day,
                    oldest, handoff, index % 9 == 0, 1 + index % 4, f"{(15 + index % 17) / 100:.2f}",
                    "0.20", 12 + index % 29,
                ))
    return (
        _csv(("cutoff", "order_id", "deadline", "age_hours", "remaining_hours", "approved_at",
              "handoff_at", "ambiguous", "seller_count", "seller_rate", "market_rate", "seller_n"), features),
        _csv(("order_id", "received_at"), labels),
    )


def write_fixture(out: Path):
    features, labels = synthetic_exports()
    source = hashlib.sha256(
        (hashlib.sha256(features.encode()).hexdigest() + hashlib.sha256(labels.encode()).hexdigest()).encode()
    ).hexdigest()
    out.mkdir(parents=True, mode=0o700)
    (out / "features.csv").write_text(features)
    (out / "labels.csv").write_text(labels)
    (out / "manifest.csv").write_text(_csv(("fingerprint", "days", "features"), [(source, 6, "features-v1")]))
