"""Offline contract checks for the CSV-to-PostgreSQL boundary."""

import csv
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.prepare_data import prepare

FIXTURES = Path(__file__).parent / "fixtures"


class PreparationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.stage = Path(directory.name)
        self.source = shutil.copytree(FIXTURES / "olist", self.stage / "input files")
        self.orders = self.source / "olist_orders_dataset.csv"

    def test_manifest_and_profile(self):
        profile = prepare(self.source, self.stage)
        self.assertEqual(profile, prepare(self.source))
        with (self.stage / "meta.csv").open() as stream:
            self.assertEqual(list(csv.reader(stream)), [[profile["fingerprint"], "4", "5", "2"]])
        orders = profile["files"]["orders"]
        self.assertEqual(orders["blanks"]["order_delivered_carrier_date"], 2)
        self.assertEqual(orders["statuses"]["canceled"], 1)
        self.assertFalse(orders["invalid_timestamps"])

    def test_quoted_multiline_fields_and_changed_fingerprint(self):
        original = prepare(self.source)
        with (self.source / "olist_sellers_dataset.csv").open("a", newline="") as stream:
            csv.writer(stream).writerow(["extra", "00001", "São,\nPaulo", "SP"])
        changed = prepare(self.source, self.stage)
        self.assertNotEqual(original["fingerprint"], changed["fingerprint"])
        self.assertEqual(changed["files"]["sellers"]["rows"], 3)
        with (self.stage / "sellers.csv").open(encoding="utf-8", newline="") as stream:
            self.assertEqual(list(csv.reader(stream))[-1][1:3], ["00001", "São,\nPaulo"])

    def test_invalid_batches_do_not_publish_metadata(self):
        data = self.orders.read_bytes()
        short = (FIXTURES / "invalid" / self.orders.name).read_bytes()
        for name, invalid in [
            ("missing", None), ("short", short), ("encoding", data + b"\xff"),
            ("header", data.replace(b"order_id,customer_id", b"customer_id,order_id")),
            ("no records", data.splitlines()[0]), ("nul", data.replace(b"multi", b"\0")),
            ("quote", data + b'"unterminated'),
        ]:
            with self.subTest(name=name):
                dest = self.stage / name
                dest.mkdir()
                if invalid is None:
                    self.orders.unlink()
                else:
                    self.orders.write_bytes(invalid)
                with self.assertRaises((OSError, ValueError, csv.Error)):
                    prepare(self.source, dest)
                self.assertFalse((dest / "meta.csv").exists())
