"""Development queries only. Optionally verify the same vectors in PostgreSQL."""
import argparse
from contextlib import ExitStack
from datetime import date
import json
import os
from pathlib import Path

from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.search import Index


def evaluate(index, cases, mode, conn=None):
    top_one = top_three = positive = abstained = 0
    for day, query, target in cases:
        day = date.fromisoformat(day)
        hits = index.search(query, day, corpus="demo", mode=mode)
        if conn is not None and mode == "vector":
            from fulfilment.retrieval.postgres import search
            if hits != search(conn, index, query, day, corpus="demo"):
                raise ValueError("PostgreSQL parity failure")
        labels = [f"{s.policy_id}.v{s.version}.{s.section}" for s in hits]
        if target is None:
            abstained += not hits
        else:
            positive += 1
            top_one += target in labels[:1]
            top_three += target in labels[:3]
        if (target is None and hits) or (target and target not in labels[:1]):
            print(f"{mode} miss | {query} | expected {target}, got {labels}")
    print(f"{mode} | first {top_one}/{positive} | top three {top_three}/{positive} | "
          f"correct abstentions {abstained}/{len(cases)-positive}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    cases = json.loads(Path("tests/fixtures/policy_queries.json").read_text())
    index = Index(load_sections())
    with ExitStack() as stack:
        conn = None
        if args.postgres:
            import psycopg
            conn = stack.enter_context(psycopg.connect(os.environ["FULFILMENT_RETRIEVAL_DSN"]))
            conn.read_only = True
        for mode in ("lexical", "vector"):
            evaluate(index, cases, mode, conn)


if __name__ == "__main__":
    main()
