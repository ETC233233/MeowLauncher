"""Verify the real --logs command against synthetic files in a temporary profile."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class LogTail(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = dict(os.environ, APPDATA=tmp.name)
        self.logs = Path(tmp.name) / "MeowLauncher" / "logs"
        self.logs.mkdir(parents=True)

    def read(self, name):
        command = [sys.executable, "-X", "utf8", str(REPO / "MeowLauncher.WinUI/Backend/sidecar.py"), "--logs", name]
        return json.loads(subprocess.check_output(command, cwd=REPO, env=self.env, timeout=10))

    def test_follow_reads_actual_tail_after_20001_and_append(self):
        path = self.logs / "demo.log"
        with path.open("wb") as file:
            for i in range(24000):
                file.write((f"{i} 中文" + "x" * 72 + "\r\n").encode())
        result = self.read(path.name)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["lines"]), 400)
        self.assertTrue(result["lines"][-1].startswith("23999 中文"))
        with path.open("ab") as file:
            file.write("最新一行".encode())
        self.assertEqual(self.read(path.name)["lines"][-1], "最新一行")

    def test_empty_small_and_missing(self):
        path = self.logs / "a.log"
        path.write_text("", encoding="utf8")
        self.assertEqual(self.read("a.log")["lines"], [])
        path.write_bytes("first\r\n\n尾行".encode())
        response = self.read("a.log")
        self.assertEqual(response["lines"], ["first", "", "尾行"])
        self.assertFalse(response["truncated"])
        self.assertEqual(response["total"], 3)
        # A requested instance with no log must not show a different game's output.
        result = self.read("gone.log")
        self.assertFalse(result["ok"])
        self.assertEqual(result["lines"], [])
        self.assertEqual([row["name"] for row in result["files"]], ["a.log"])

    def test_very_long_line_is_bounded_not_empty(self):
        path = self.logs / "large.log"
        path.write_bytes(b"x" * (2 * 1024 * 1024) + b"end")
        response = self.read(path.name)
        self.assertTrue(response["truncated"])
        self.assertEqual(len(response["lines"]), 1)
        self.assertTrue(response["lines"][0].startswith("…"))
        self.assertTrue(response["lines"][0].endswith("end"))
        self.assertLessEqual(len(response["lines"][0]), 1024 * 1024 + 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
