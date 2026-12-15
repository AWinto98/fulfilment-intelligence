"""Replay three synthetic Codex Luna investigations through the local agent."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fulfilment.ai.agent import Replay, investigate
from fulfilment.ai.tools import Tools
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/investigations.json"


def populate(conn):
    demo(conn)
    earlier = "2018-04-01 09:00:00"
    conn.execute("INSERT INTO mornings VALUES ('demo',?,10)", (earlier,))
    for i in range(1, 11):
        key = f"earlier-{i:02}"
        conn.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            "demo", earlier, key, "2018-04-04 00:00:00", 12, 63, "2018-04-01 07:00:00",
            None, "Approved", False, 1, "seller-a", 20, .05, .08, "Check the missing handoff with the seller.",
        ))
        conn.executemany("INSERT INTO rankings VALUES (?,?,?,?,?,?,?)", [
            ("demo", earlier, strategy, i, key, 0, "Synthetic ranking.")
            for strategy in ("deadline", "milestone")
        ])


def synthetic_tools(path):
    build_sqlite(path, populate)
    selection = Selection(run_id="demo", cutoff="2018-05-01T09:00:00")
    return Tools(Service(Database(path)), selection, sellers={"S1": "seller-a"})


def main():
    with TemporaryDirectory() as tmp:
        tools = synthetic_tools(Path(tmp) / "conversations.sqlite")
        for case in json.loads(FIXTURE.read_text()):
            answer = investigate(tools, Replay(case["turns"]), case["question"])
            print(f'\n{case["question"]}\n{answer.status} | {answer.rounds} rounds | {", ".join(answer.calls)}')
            for fact in answer.findings:
                print(f"[{fact.id}] {fact.text}")
            for text in answer.limitations:
                print(text)
            print(f"Human review required. Trace {answer.request_id} ({len(answer.events)} events).")


if __name__ == "__main__":
    main()
