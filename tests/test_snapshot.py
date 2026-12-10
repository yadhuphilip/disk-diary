import os
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "server"))

import snapshot  # noqa: E402


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (snapshot.DATA, snapshot.HISTORY)
        snapshot.DATA = self.tmp.name
        snapshot.HISTORY = os.path.join(self.tmp.name, "disk_history.csv")

    def tearDown(self):
        snapshot.DATA, snapshot.HISTORY = self.old
        self.tmp.cleanup()

    def test_read_disk_returns_positive_total(self):
        total, used, free = snapshot.read_disk("/")
        self.assertGreater(total, 0)
        self.assertGreaterEqual(used, 0)
        self.assertGreaterEqual(free, 0)

    def test_snapshot_creates_one_row(self):
        row = snapshot.take_snapshot()
        rows = snapshot.read_history()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], row["date"])

    def test_snapshot_upserts_instead_of_appending(self):
        snapshot.take_snapshot()
        snapshot.take_snapshot()
        self.assertEqual(len(snapshot.read_history()), 1)

    def test_history_skips_malformed_rows(self):
        with open(snapshot.HISTORY, "w") as f:
            f.write("date,total_bytes,used_bytes,free_bytes\n")
            f.write("2026-01-01,100,60,40\n")
            f.write("broken,row\n")
        rows = snapshot.read_history()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["used_bytes"], 60)


if __name__ == "__main__":
    unittest.main()
