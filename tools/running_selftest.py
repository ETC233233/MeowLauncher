"""运行中游戏的进程身份与目录隔离测试（不启动真实游戏）。"""
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "MeowLauncher.WinUI/Backend")]
import sidecar


class _FakeKernel:
    def __init__(self, handle=0, terminate=0):
        self.handle = handle
        self.terminate = terminate

    def OpenProcess(self, *args):
        return self.handle

    def TerminateProcess(self, *args):
        return self.terminate

    def CloseHandle(self, *args):
        return 1


class RunningIdentity(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "uses a real Windows process creation timestamp")
    def test_pid_alive_checks_creation_stamp(self):
        ident = sidecar._process_identity(os.getpid())
        self.assertTrue(ident["image"])
        self.assertTrue(ident["created"])
        with patch.object(sidecar, "_GAME_PROCESS_NAMES", (ident["image"],)):
            row = {"pid": os.getpid(), "image": ident["image"], "created": ident["created"],
                   "startedAt": int(time.time() * 1000)}
            self.assertTrue(sidecar.pid_alive(os.getpid(), row))
            self.assertFalse(sidecar.pid_alive(os.getpid(), {**row, "created": ident["created"] + 1}))
            self.assertFalse(sidecar.pid_alive(os.getpid(), {**row, "image": "javaw.exe"}))
            legacy = {"pid": os.getpid(), "startedAt": int(time.time() * 1000)}
            self.assertTrue(sidecar.pid_alive(os.getpid(), legacy))
            old = {"pid": os.getpid(), "startedAt": int(time.time() * 1000) - 60000}
            self.assertFalse(sidecar.pid_alive(os.getpid(), old))

    def test_kill_tree_does_not_ignore_taskkill_failure(self):
        failed = SimpleNamespace(returncode=1)
        with patch.object(sidecar.subprocess, "run", return_value=failed) as run, \
                patch.object(sidecar.ctypes, "windll", SimpleNamespace(kernel32=_FakeKernel()), create=True):
            self.assertFalse(sidecar._kill_tree(1234))
            run.assert_called_once()
        with patch.object(sidecar.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
            self.assertTrue(sidecar._kill_tree(1234))
        with patch.object(sidecar.subprocess, "run", return_value=failed), \
                patch.object(sidecar.ctypes, "windll", SimpleNamespace(kernel32=_FakeKernel(77, 1)), create=True):
            self.assertTrue(sidecar._kill_tree(1234))

    def test_stop_game_failure_keeps_running_row(self):
        row = {"pid": 111, "version": "26.3", "root": r"C:\mcA", "startedAt": 1}
        saved = []
        with patch.object(sidecar, "_prune_running_locked", return_value=[row]), \
                patch.object(sidecar, "_kill_tree", return_value=False), \
                patch.object(sidecar, "pid_alive", return_value=True), \
                patch.object(sidecar, "_save_running", side_effect=saved.append):
            result = sidecar.stop_game(pid=111, root=r"C:\mcA")
        self.assertFalse(result["ok"])
        self.assertEqual(saved, [[row]])
        self.assertEqual(result["running"], [row])

    def test_stop_game_isolates_same_version_by_root(self):
        row_a = {"pid": 111, "version": "26.3", "root": r"C:\mcA", "startedAt": 1}
        row_b = {"pid": 222, "version": "26.3", "root": r"C:\mcB", "startedAt": 2}
        saved = []
        killed = []
        with patch.object(sidecar, "_prune_running_locked", return_value=[row_a, row_b]), \
                patch.object(sidecar, "_kill_tree", side_effect=lambda pid: killed.append(pid) or True), \
                patch.object(sidecar, "_save_running", side_effect=saved.append):
            result = sidecar.stop_game(vid="26.3", root=r"C:\mcA")
        self.assertTrue(result["ok"])
        self.assertEqual(killed, [111])
        self.assertEqual(saved, [[row_b]])
        self.assertEqual([row["pid"] for row in result["running"]], [222])


if __name__ == "__main__":
    unittest.main(verbosity=2)
