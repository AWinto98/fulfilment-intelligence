"""Offline review examples. No server, source dataset or credentials required."""
from pathlib import Path
from tempfile import TemporaryDirectory

from fulfilment.ai.briefing import Fake, Limits, generate
from fulfilment.ai.evidence import packet
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service


def main():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.sqlite"
        build_sqlite(path, demo)
        service = Service(Database(path))
        selection = Selection(run_id="demo", cutoff="2018-05-01T09:00:00")
        morning = packet(service, selection)
        order = packet(service, selection, "order-001")
        for result in (generate(morning, Fake()), generate(order, Fake()),
                       generate(order, Fake(), Limits(input_bytes=1))):
            print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
