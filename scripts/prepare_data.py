"""Profile Olist CSVs offline and optionally stage a validated batch for psql."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

HEADERS = {
    "orders": ("order_id customer_id order_status order_purchase_timestamp "
               "order_approved_at order_delivered_carrier_date "
               "order_delivered_customer_date order_estimated_delivery_date").split(),
    "order_items": ("order_id order_item_id product_id seller_id shipping_limit_date "
                    "price freight_value").split(),
    "sellers": "seller_id seller_zip_code_prefix seller_city seller_state".split(),
}


def inspect_file(source, table, output):
    path = source / f"olist_{table}_dataset.csv"
    # Parse exactly the bytes being fingerprinted, even if the source changes later.
    data = path.read_bytes()
    rows = csv.reader(io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig",
                                      newline=""), strict=True)
    fields = HEADERS[table]
    if next(rows, None) != fields:
        raise ValueError(f"{path.name}: missing or unexpected header")
    blanks, statuses, invalid_dates = Counter(), Counter(), Counter()
    writer = csv.writer(output) if output else None
    if writer:
        writer.writerow(fields)
    count = 0
    for row in rows:
        if len(row) != len(fields) or any("\0" in value for value in row):
            raise ValueError(f"{path.name}: invalid record ending on line {rows.line_num}")
        for key, value in zip(fields, row):
            if not value.strip():
                blanks[key] += 1
            elif key == "order_status":
                statuses[value] += 1
            elif key.endswith(("_date", "_timestamp", "_at")):
                try:
                    datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    invalid_dates[key] += 1
        if writer:
            writer.writerow(row)
        count += 1
    if not count:
        raise ValueError(f"{path.name}: no data rows")
    report = dict(rows=count, sha256=hashlib.sha256(data).hexdigest(), blanks=blanks,
                  invalid_timestamps=invalid_dates)
    if table == "orders":
        report["statuses"] = statuses
    return report


def prepare(source, destination=None):
    report = {}
    for table in HEADERS:
        if destination:
            with (destination / f"{table}.csv").open("x", encoding="utf-8", newline="") as out:
                report[table] = inspect_file(source, table, out)
        else:
            report[table] = inspect_file(source, table, None)
    digests = "".join(item["sha256"] for item in report.values())
    fingerprint = hashlib.sha256(digests.encode("ascii")).hexdigest()
    if destination:
        with (destination / "meta.csv").open("x", encoding="ascii", newline="") as out:
            csv.writer(out).writerow([fingerprint, *(item["rows"] for item in report.values())])
    return {"fingerprint": fingerprint, "files": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", nargs="?", type=Path, help="empty staging directory")
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.source, args.destination), indent=2))
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"CSV validation failed: {error}\n")
