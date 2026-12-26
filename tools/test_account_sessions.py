"""Offline regression tests for the WinUI sidecar's Microsoft login and refresh."""
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml2 import auth, session

spec = importlib.util.spec_from_file_location("account_sidecar", ROOT / "MeowLauncher.WinUI/Backend/sidecar.py")
sidecar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sidecar)
A = "11223344556677889900aabbccddeeff"
B = "00112233445566778899aabbccddeeff"


class AccountSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(sidecar, "settings_path", return_value=Path(tmp.name) / "settings.json"))
        self.original = {"uuid": A, "name": "former", "type": "microsoft", "access_token": "old",
                         "refresh_token": "fixture-refresh", "skinVariant": "classic"}
        sidecar.save_settings({"accounts": [self.original], "active": A + "|former", "directory": "before"})

    def test_oauth_error_code_survives_localized_description(self):
        for code in ("authorization_pending", "slow_down"):
            with self.subTest(code=code):
                body = json.dumps({"error": code, "error_description": "Localized message."}).encode()
                error = HTTPError(auth.TOKEN_URL, 400, "", {}, io.BytesIO(body))
                with patch.object(auth.urllib.request, "urlopen", side_effect=error):
                    result = sidecar.ms_poll("fixture")
                self.assertTrue(result.get("pending"))
                self.assertEqual(code == "slow_down", result.get("slowDown", False))

    def test_profile_probe_rejects_different_owner(self):
        profile = io.BytesIO(json.dumps({"id": B}).encode())
        with patch.object(sidecar.urllib.request, "urlopen", return_value=profile):
            self.assertFalse(sidecar._mc_probe_alive("fixture", A))

    def test_account_switch_during_probe_invalidates_stale_token(self):
        def probe(*args):
            sidecar.save_settings({"accounts": [{**self.original, "uuid": B}], "active": B + "|other"})
            return True
        with patch.object(sidecar, "_mc_refresh_session", return_value=""), \
             patch.object(sidecar, "_MC_PROBE_KEY", None), patch.object(sidecar, "_mc_probe_alive", side_effect=probe):
            self.assertEqual("", sidecar._mc_access_token())

    def test_validate_rejects_different_minecraft_identity(self):
        with patch.object(auth, "minecraft_profile", return_value={"name": "other", "id": B}), \
             patch.object(auth, "entitlements", return_value=["game_minecraft"]):
            with self.assertRaises(session.SessionError) as raised:
                session.validate_account(self.original, "fixture")
            self.assertTrue(raised.exception.need_login)
        self.assertEqual(A, self.original["uuid"])

    def test_same_uuid_rename_is_valid(self):
        old = {**self.original, "uuid": "11223344-5566-7788-9900-AABBCCDDEEFF"}
        with patch.object(auth, "minecraft_profile", return_value={"name": "renamed", "id": A}), \
             patch.object(auth, "entitlements", return_value=["game_minecraft"]):
            validated = session.validate_account(old, "fixture")
        self.assertEqual((A, "renamed"), (validated["uuid"], validated["name"]))

    def test_login_keeps_other_identities_and_concurrent_changes(self):
        def finish(*args):
            saved = sidecar.load_settings()
            saved["accounts"] += [{"type": "offline", "name": "same", "uuid": "offline"},
                                  {"type": "microsoft", "name": "same", "uuid": B}]
            saved["directory"] = "changed"
            sidecar.save_settings(saved)
            return {**self.original, "uuid": A, "name": "same", "access_token": "fresh"}
        with patch.object(auth, "_post_form", return_value={"access_token": "msa"}), \
             patch.object(session, "from_msa", side_effect=finish), \
             patch.object(auth, "minecraft_profile", return_value={}), patch.object(sidecar, "_cache_profile_textures"):
            self.assertTrue(sidecar.ms_poll("fixture")["ok"])
        saved = sidecar.load_settings()
        self.assertEqual("changed", saved["directory"])
        self.assertCountEqual([B, A, "offline"], [a["uuid"] for a in saved["accounts"]])
        self.assertEqual(A + "|same", saved["active"])

    def test_refresh_merges_only_session_fields_and_updates_renamed_key(self):
        def finish(*args):
            sidecar.save_settings({"accounts": [{**self.original, "skinVariant": "slim"}],
                                   "active": A + "|former", "directory": "changed"})
            return {**self.original, "name": "renamed", "access_token": "new"}
        with patch.object(auth, "refresh_msa", return_value={"access_token": "msa"}), \
             patch.object(session, "from_msa", side_effect=finish):
            self.assertEqual("new", sidecar._mc_refresh_session(sidecar.load_settings(), self.original))
        saved = sidecar.load_settings()
        self.assertEqual(("changed", "slim", "renamed", A + "|renamed"), (saved["directory"],
                         saved["accounts"][0]["skinVariant"], saved["accounts"][0]["name"], saved["active"]))

    def test_refresh_does_not_resurrect_logged_out_account(self):
        def finish(*args):
            sidecar.save_settings({"accounts": [], "noAccount": True})
            return {**self.original, "access_token": "fresh"}
        with patch.object(auth, "refresh_msa", return_value={"access_token": "msa"}), \
             patch.object(session, "from_msa", side_effect=finish):
            self.assertEqual("", sidecar._mc_refresh_session(sidecar.load_settings(), self.original))
        self.assertEqual([], sidecar.load_settings()["accounts"])


    def test_logout_cannot_interleave_between_refresh_check_and_write(self):
        # Old code read/validated the identity before acquiring the settings
        # lock; force the actual delete command into precisely that gap.
        compare = sidecar._same_microsoft_account
        deletion = []
        contenders = []
        lock = sidecar.settings_path().with_suffix(".lock")
        def logout():
            deletion.append(sidecar.delete_account(A + "|former"))
        def interleave(left, right):
            result = compare(left, right)
            try:
                with sidecar.lock_file(lock, timeout=0):
                    pass
            except sidecar.BusyError:
                # The transaction owns the lock. A competing delete can wait,
                # then remove the resulting session without being overwritten.
                worker = threading.Thread(target=logout, daemon=True)
                contenders.append(worker)
                worker.start()
            else:
                # On the pre-fix path deletion completes exactly before save.
                logout()
            return result
        with patch.object(auth, "refresh_msa", return_value={"access_token": "msa"}), \
             patch.object(session, "from_msa", return_value={**self.original, "access_token": "fresh"}), \
             patch.object(sidecar, "_same_microsoft_account", side_effect=interleave):
            sidecar._mc_refresh_session(sidecar.load_settings(), self.original)
        for worker in contenders:
            worker.join(10)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(deletion), 1)
        self.assertTrue(deletion[0]["ok"])
        saved = sidecar.load_settings()
        self.assertEqual([], saved["accounts"])
        self.assertEqual("", saved["active"])
        self.assertEqual({}, sidecar.active_account(saved))
        self.assertEqual("before", saved["directory"])

    def test_concurrent_account_additions_preserved(self):
        rendezvous = threading.Barrier(4)
        results = []
        def add(i):
            rendezvous.wait(timeout=5)
            results.append(sidecar.add_offline_account("fixture" + str(i)))
        workers = [threading.Thread(target=add, args=(i,), daemon=True) for i in range(4)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(10)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(results), 4)
        self.assertTrue(all(row["ok"] for row in results))
        entries = sidecar.load_settings()["accounts"]
        self.assertEqual(len(entries), 5)
        self.assertCountEqual([a["name"] for a in entries], ["former"] + ["fixture" + str(i) for i in range(4)])

    def test_reorder_keeps_duplicate_entries_without_repeating_credentials(self):
        first = sidecar.add_offline_account("fixture")["active"]
        sidecar.add_offline_account("fixture")
        result = sidecar.reorder_accounts(first + ";" + first + ";" + A + "|former")
        self.assertTrue(result["ok"])
        self.assertEqual(["fixture", "fixture", "former"],
                         [a["name"] for a in sidecar.load_settings()["accounts"]])


if __name__ == "__main__":
    unittest.main()
