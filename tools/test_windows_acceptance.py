"""Portable regression tests for evidence validation (not GUI/installer acceptance)."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

HELPERS = Path(__file__).resolve().parent / "windows-acceptance"
sys.path.insert(0, str(HELPERS))
from capture import Blocked, guard
from datetime import datetime, timezone
from startup_diagnostics import summarize_event, safe_startup_message
from gallery import stage
from inventory import inventory
from routes import routes


class EvidenceTests(unittest.TestCase):
    def test_only_hosted_desktop_can_launch(self):
        with patch.dict("os.environ", {"GITHUB_ACTIONS":"true", "RUNNER_ENVIRONMENT":"self-hosted"}, clear=True):
            with self.assertRaisesRegex(Blocked, "disposable"):
                guard()

    def test_startup_event_scoped_to_actual_candidate_pid_path_and_time(self):
        exe = r"C:\test\MeowLauncher.WinUI.exe"
        xml = f"""<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">
          <System><EventID>1000</EventID><TimeCreated SystemTime="2026-12-25T12:00:10.000Z"/></System>
          <EventData><Data Name="AppName">MeowLauncher.WinUI.exe</Data>
            <Data Name="AppPath">{exe}</Data><Data Name="ProcessId">0x12a</Data>
            <Data Name="ModuleName">KERNELBASE.dll</Data><Data Name="ExceptionCode">e0434352</Data>
          </EventData></Event>"""
        start=datetime(2026,12,25,12,0,0,tzinfo=timezone.utc)
        self.assertEqual(summarize_event(xml,298,start,exe),dict(event=1000,faulting_module="KERNELBASE.dll",exception_code="e0434352"))
        self.assertIsNone(summarize_event(xml,299,start,exe))
        self.assertIsNone(summarize_event(xml,298,start,r"C:\other\MeowLauncher.WinUI.exe"))
        self.assertIsNone(summarize_event(xml,298,start.replace(hour=13),exe))

    def test_startup_message_keeps_xaml_line_but_redacts_external_path_and_url(self):
        msg=safe_startup_message(r'Failed ms-appx:///Themes/AppTheme.xaml [Line: 12] file C:\Users\Guest\app.json; https://example.test/private?token=foo')
        self.assertIn("ms-appx:///Themes/AppTheme.xaml [Line: 12]",msg)
        self.assertNotIn("Guest",msg)
        self.assertNotIn("example.test",msg)
        self.assertNotIn("foo",msg)

    def test_route_names_unique_and_safe(self):
        self.assertEqual(len(routes), len({r[1] for r in routes}))
        for _, slug, _, marker, _ in routes:
            self.assertRegex(slug, r"^[a-z0-9-]+$")
            self.assertTrue(marker)

    def test_source_index_includes_every_declared_view(self):
        views = {p.name for p in (HELPERS.parents[1]/"MeowLauncher.WinUI"/"Views").glob("*.xaml")}
        indexed = {Path(row["file"]).name for row in inventory()["surfaces"] if row["kind"] == "Page"}
        self.assertEqual(views, indexed)

    def test_gallery_refuses_wrong_sha_tampering_and_no_images(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            # Test-only sentinel header, not a screenshot; never published.
            f = root / "home.png"
            f.write_bytes(b"\x89PNG\r\n\x1a\n"+b"\x00\x00\x00\rIHDR"+struct.pack(">II",640,400))
            sha = "a"*40
            report = {"commit":sha,"run_id":"1","run_attempt":"1","status":"blocked","routes":[
                {"id":"home","image":"home.png","width":640,"height":400,"sha256":hashlib.sha256(f.read_bytes()).hexdigest(),"status":"captured"}]}
            save = lambda: (root/"report.json").write_text(json.dumps(report),encoding="utf8")
            save()
            with self.assertRaisesRegex(ValueError,"candidate"):
                stage(root,root/"out","b"*40,"x")
            f.write_bytes(f.read_bytes()+b"tampered")
            with self.assertRaisesRegex(ValueError,"identical"):
                stage(root,root/"out",sha,"x")
            report["routes"][0]["status"]="blocked"; save()
            with self.assertRaisesRegex(ValueError,"No captured"):
                stage(root,root/"out",sha,"x")
            self.assertFalse((root/"out").exists())


if __name__ == "__main__":
    unittest.main()
