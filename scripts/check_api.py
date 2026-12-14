"""Compare a loaded operational API with every Phase 3 queue, without printing IDs."""
import argparse
import csv
from itertools import groupby
from pathlib import Path

from fastapi.testclient import TestClient

from fulfilment.api.main import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--explanations", action="store_true")
    args = parser.parse_args()
    compared = 0
    pages = 0
    with TestClient(create_app()) as client:
        def get(path, **params):
            response = client.get(path, params=params)
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}, request {response.headers['x-request-id']}")
            return response.json()

        get("/ready")
        mornings = {}
        while True:
            result = get("/v1/mornings", run_id=args.run.name, offset=len(mornings), limit=100)
            if not result:
                break
            mornings.update({day["cutoff"]: day["eligible"] for day in result})
        with (args.run / "manifest.csv").open() as source:
            if len(mornings) != int(next(csv.DictReader(source))["days"]):
                raise ValueError("Morning count mismatch")
        with (args.run / "queue.csv").open() as source:
            for (cutoff, strategy), group in groupby(csv.DictReader(source),
                                                   key=lambda row: (row["cutoff"], row["strategy"])):
                day = cutoff.replace(" ", "T")
                payload = get("/v1/queue", run_id=args.run.name, cutoff=day, strategy=strategy, limit=100)
                if payload["eligible"] != mornings[day] or payload["selected"] != min(mornings[day], 100):
                    raise ValueError("Queue count mismatch")
                for row, actual in zip(group, payload["orders"], strict=True):
                    if (actual["rank"] != int(row["rank"]) or actual["score"] != int(row["score"])
                            or actual["deadline"] != row["deadline"].replace(" ", "T")
                            or any(actual[k] != row[k] for k in ["order_id", "reason", "action", "milestone"])):
                        raise ValueError("SQL queue mismatch")
                    compared += 1
                pages += 1
        if compared != sum(2 * min(n, 100) for n in mornings.values()):
            raise ValueError("Missing selected rows")
        if args.explanations:
            params = dict(run_id=args.run.name, cutoff="2018-04-02T09:00:00")
            with Path("artifacts/ml/v1/scores.csv").open() as stream:
                for row in csv.DictReader(stream):
                    if int(row["rank"]) not in (1, 101):
                        continue
                    record = get("/v1/orders/" + row["order_id"] + "/explanation", **params)
                    if record["status"] != "available" or abs(record["score"] - float(row["risk"])) > 1e-6:
                        raise ValueError("Explanation mismatch")
                    if row["rank"] == "101":
                        break
                else:
                    raise ValueError("Expected a rank 101 example")
            print("Verified queued and on-demand model explanations.")
    print(f"Matched {compared} SQL selections over {pages} queues and {len(mornings)} mornings.")


if __name__ == "__main__":
    main()
