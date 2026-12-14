"""Owner-only command. The HTTP process never runs migrations or imports."""
import argparse
from contextlib import closing
from pathlib import Path
import os
import sqlite3

import psycopg

from .load import load_run

SCHEMA = Path(__file__).with_name("schema.sql")


def build_sqlite(path, populate):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(SCHEMA.read_text())
            populate(conn)
            conn.execute("ANALYZE")
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def demo(conn):
    """Deterministic invented morning with enough rows for pagination, plus an empty day."""
    day = "2018-05-01 09:00:00"
    conn.execute("INSERT INTO runs VALUES ('demo','synthetic','demo-v1',100,'daily')")
    conn.executemany("INSERT INTO mornings VALUES ('demo',?,?)", [(day, 120), ("2018-05-02 09:00:00", 0)])
    for i in range(1, 121):
        key = f"order-{i:03}"
        old = i > 60
        approved = "2018-04-28 09:00:00" if old else "2018-05-01 07:00:00"
        action = "Check the missing handoff with the seller."
        conn.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("demo", day, key, "2018-05-04 00:00:00", 96 if old else 12, 63,
                      approved, None, "Approved", False, 1, "seller-a" if old else "seller-b",
                      30 if old else 4, .1 if old else .08, .08, action))
        conn.executemany("INSERT INTO rankings VALUES (?,?,?,?,?,?,?)", [
            ("demo", day, "deadline", i, key, 0, "Earliest deadline, then order ID. " + action),
            ("demo", day, "milestone", i-60 if old else i+60, key, 4 if old else 0,
             ("Approval overdue, aged order and seller rate above market. " if old else
              "No milestone points. ") + action),
        ])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--run", type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--sqlite", type=Path)
    target.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    if args.postgres:
        if args.demo:
            parser.error("The synthetic demo uses --sqlite")
        with psycopg.connect(connect_timeout=5) as conn:
            load_run(conn, args.run)
    else:
        build_sqlite(args.sqlite, demo if args.demo else lambda db: load_run(db, args.run))
    print("Loaded", "demo" if args.demo else args.run.name)


if __name__ == "__main__":
    main()
