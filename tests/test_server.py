import json
import os
import sys
import tempfile
import time
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "server"))

import server  # noqa: E402


class ScanPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (server.DATA, server.CACHE_FILE, server.LARGEST_CACHE)
        server.DATA = self.tmp.name
        server.CACHE_FILE = os.path.join(self.tmp.name, "scan_cache.json")
        server.LARGEST_CACHE = os.path.join(self.tmp.name, "largest_cache.json")

    def tearDown(self):
        server.DATA, server.CACHE_FILE, server.LARGEST_CACHE = self.old
        self.tmp.cleanup()

    def test_scan_file_returns_size(self):
        path = os.path.join(self.tmp.name, "file.bin")
        with open(path, "wb") as f:
            f.write(b"x" * 1234)
        data, status = server.scan_path(path)
        self.assertEqual(status, 200)
        self.assertEqual(data["type"], "file")
        self.assertEqual(data["size"], 1234)

    def test_scan_dir_lists_children(self):
        with open(os.path.join(self.tmp.name, "a.txt"), "wb") as f:
            f.write(b"x" * 4096)
        os.makedirs(os.path.join(self.tmp.name, "sub"))
        data, status = server.scan_path(self.tmp.name)
        self.assertEqual(status, 200)
        names = {e["name"]: e for e in data["entries"]}
        self.assertIn("a.txt", names)
        self.assertTrue(names["sub"]["is_dir"])
        self.assertGreaterEqual(data["total"], 4096)

    def test_scan_missing_path_returns_404(self):
        data, status = server.scan_path("/definitely/not/here")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_largest_payload_reads_fresh_cache_without_scanning(self):
        path = os.path.join(self.tmp.name, "big.bin")
        with open(path, "wb") as f:
            f.write(b"x" * 100)
        with open(server.LARGEST_CACHE, "w") as f:
            json.dump({
                "version": server.LARGEST_VERSION,
                "ts": time.time(),
                "generated_at": "2026-01-01T00:00:00",
                "root": server.LARGEST_ROOT,
                "files": [{"path": path, "size": 100}],
            }, f)
        payload = server.largest_payload(5)
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["files"][0]["path"], path)

    def test_largest_payload_drops_vanished_files(self):
        with open(server.LARGEST_CACHE, "w") as f:
            json.dump({
                "version": server.LARGEST_VERSION,
                "ts": time.time(),
                "generated_at": "2026-01-01T00:00:00",
                "root": server.LARGEST_ROOT,
                "files": [{"path": "/nope/gone.bin", "size": 10}],
            }, f)
        calls = []
        old = server.start_largest_scan
        server.start_largest_scan = lambda root: calls.append(root)
        try:
            payload = server.largest_payload(5)
        finally:
            server.start_largest_scan = old
        self.assertEqual(payload["status"], "scanning")
        self.assertEqual(payload["files"], [])
        self.assertEqual(calls, [server.LARGEST_ROOT])


if __name__ == "__main__":
    unittest.main()
