"""Verify the real --logs command against synthetic files in a temporary profile."""
import hashlib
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
        self.env = dict(os.environ, APPDATA=tmp.name, LOCALAPPDATA=tmp.name)
        self.logs = Path(tmp.name) / "MeowLauncher" / "logs"
        self.logs.mkdir(parents=True)

    def read(self, name="", vid=None, root=None):
        command = [sys.executable, "-X", "utf8", str(REPO / "MeowLauncher.WinUI/Backend/sidecar.py"), "--logs", name]
        if vid is not None:
            command += ["--log-instance", vid]
        env = dict(self.env)
        if root is not None:
            env["MEOW_MC_DIR"] = str(root)
        return json.loads(subprocess.check_output(command, cwd=REPO, env=env, timeout=10))

    def fixture(self, name, *, isolated=True):
        root = self.logs.parent.parent / name
        instance = root / "versions" / "测试实例"
        instance.mkdir(parents=True)
        (instance / "测试实例.json").write_text(json.dumps({"id": "测试实例"}), encoding="utf8")
        log_dir = (instance if isolated else root) / "logs"
        log_dir.mkdir()
        return root, log_dir

    def test_same_name_in_distinct_roots_uses_explicit_game_log(self):
        root_a, a = self.fixture("root A")
        root_b, b = self.fixture("root B")
        (a / "latest.log").write_text("只属于 A", encoding="utf8")
        (b / "latest.log").write_text("只属于 B", encoding="utf8")
        (b / "old.log").write_text("B 历史", encoding="utf8")
        default = self.read("", "测试实例", root_a)
        self.assertTrue(default["ok"], default)
        self.assertEqual(default["lines"], ["只属于 A"])
        self.assertEqual(Path(default["dir"]), a)
        self.assertEqual(default["file"], "latest.log")
        second = self.read("old.log", "测试实例", root_b)
        self.assertEqual(second["lines"], ["B 历史"])
        self.assertFalse(self.read("old.log", "测试实例", root_a)["ok"])

    def test_shared_root_logs_and_missing_instance_never_fallback(self):
        root, log_dir = self.fixture("shared", isolated=False)
        (log_dir / "latest.log").write_text("shared", encoding="utf8")
        self.assertEqual(self.read("", "测试实例", root)["lines"], ["shared"])
        self.assertFalse(self.read("", "absent", root)["ok"])
        self.assertFalse(self.read("", "", root)["ok"])

    def test_legacy_launcher_log_requires_matching_root_and_only_latest_segment(self):
        root_a, _ = self.fixture("A")
        root_b, _ = self.fixture("B")
        def marker(root):
            tag = hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(root)))).hexdigest()[:20]
            return "[MeowLauncher] Java launch " + tag + "\n"
        stdout = self.logs / "测试实例.log"
        stdout.write_text(marker(root_a) + "older A\n" + marker(root_b) + "latest B", encoding="utf8", newline="")
        self.assertFalse(self.read("", "测试实例", root_a)["ok"])
        result = self.read("", "测试实例", root_b)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["lines"], [marker(root_b).strip(), "latest B"])
        stdout.write_text("unknown origin", encoding="utf8")
        self.assertFalse(self.read("", "测试实例", root_b)["ok"])

    def test_linked_log_is_not_read(self):
        root, directory = self.fixture("linked")
        external = self.logs / "other.log"
        external.write_text("other", encoding="utf8")
        try:
            (directory / "latest.log").symlink_to(external)
        except OSError as exc:
            self.skipTest(f"Fixture symlink not permitted: {exc}")
        self.assertFalse(self.read("", "测试实例", root)["ok"])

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
