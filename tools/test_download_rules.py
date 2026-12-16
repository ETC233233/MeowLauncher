"""Loader eligibility and API ordering; all metadata mocked, no user files changed."""
import importlib.util, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ml2 import loaders
spec=importlib.util.spec_from_file_location('sidecar_download',Path(__file__).resolve().parents[1]/'MeowLauncher.WinUI/Backend/sidecar.py')
sidecar=importlib.util.module_from_spec(spec);spec.loader.exec_module(sidecar)
class DownloadRules(unittest.TestCase):
    def test_189_only_queries_forge(self):
        self.assertEqual([k for k in ('fabric','forge','neoforge','quilt') if loaders.can_query_loader('1.8.9',k)],['forge'])
    def test_old_quilt_skips_network(self):
        with patch.object(loaders,'_get_json',side_effect=AssertionError('no network')):
            self.assertEqual(loaders.available_versions_raw('1.8.9','quilt'),[])
    def test_sidecar_old_loader_skips_worker(self):
        with patch.object(loaders,'available_versions_raw',side_effect=AssertionError('no request')):
            self.assertEqual(sidecar.loader_versions('1.8.9','quilt')['versions'],[])
    def test_neoforge_boundary(self):
        self.assertFalse(loaders.can_query_loader('1.19.4','neoforge'))
        self.assertTrue(loaders.can_query_loader('1.20.1','neoforge'))
    def test_snapshot_index_membership(self):
        with patch.object(loaders,'_get_json',return_value=[{'version':'26.3-snapshot-1'}]):
            self.assertTrue(loaders.loader_game_supported('26.3-snapshot-1','fabric'))
            self.assertFalse(loaders.loader_game_supported('26.3-snapshot-2','fabric'))
    def test_index_failure_is_not_unsupported(self):
        with patch.object(loaders,'_get_json',return_value=None):
            with self.assertRaises(RuntimeError):loaders.loader_game_supported('1.20.1','quilt')
    def test_unlisted_release_skips_loader_query(self):
        with patch.object(loaders,'_get_json',return_value=[{'version':'1.20.1'}]) as request:
            self.assertEqual(loaders.available_versions_raw('1.20.2','quilt'),[])
            self.assertEqual(request.call_count,1)
            self.assertTrue(request.call_args.args[0].endswith('/versions/game'))
    def test_ancient_versions_skip(self):
        for game in ('b1.7.3','a1.2.6','rd-132211'):
            for kind in ('fabric','forge','neoforge','quilt'):self.assertFalse(loaders.can_query_loader(game,kind))
    def test_reject_incompatible_install_before_download(self):
        with patch('ml2.net.mojang_versions',side_effect=AssertionError('must not download')):
            with self.assertRaisesRegex(RuntimeError,'不支持'):sidecar.install_version('1.8.9','quilt')
    def api_rows(self):
        return [{'id':v,'project_id':loaders.FABRIC_API[0],'version_number':v,'date_published':d,'loaders':['fabric'],'game_versions':['1.20.1']}
                for v,d in [('old','2024-01-01T00:00:00Z'),('new','2025-01-01T00:00:00Z'),('middle','2024-07-01T00:00:00Z')]]
    def test_fresh_api_descending(self):
        with patch.object(loaders,'_cache_get',return_value=None),patch.object(loaders,'_cache_put'),patch('ml2.net.modrinth_versions',return_value=self.api_rows()):
            self.assertEqual([r['id'] for r in loaders.api_mod_versions(loaders.FABRIC_API[0],'1.20.1')],['new','middle','old'])
    def test_cached_api_also_sorted_and_filtered(self):
        rows=self.api_rows()+[{'id':'wrong','project_id':'other'}]
        with patch.object(loaders,'_cache_get',return_value=rows),patch.object(loaders,'_cache_put'),patch('ml2.net.modrinth_versions',side_effect=AssertionError('cache hit')):
            self.assertEqual([r['id'] for r in loaders.api_mod_versions(loaders.FABRIC_API[0],'1.20.1')],['new','middle','old'])
    def test_quilt_not_using_fabric_api(self):
        with patch.object(loaders,'_cache_get',return_value=None),patch.object(loaders,'_cache_put'),patch('ml2.net.modrinth_versions',return_value=[]) as query:
            loaders.api_mod_versions(loaders.QUILTED_API[0],'1.20.1')
            query.assert_called_once_with(loaders.QUILTED_API[0],loaders=['quilt'],game_versions=['1.20.1'])

class ForgeCatalog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "forge.json"
        self.enterContext(patch.object(loaders, "_meta_cache_path", return_value=self.path))
        self.enterContext(patch.object(loaders, "_get_json", side_effect=AssertionError("legacy game index")))
        self.mirror = self.enterContext(patch.object(loaders.net, "_mirror_base", return_value=loaders.net.BMCLAPI))
        self.xml = self.enterContext(patch.object(loaders, "_get", return_value=self.metadata()))
        self.api = self.enterContext(patch.object(loaders.net, "_get_raw", side_effect=self.lookup))
        self.promos = {"26.3-recommended": "66.1.12", "26.4-latest": "67.0.5"}
        self.rows = [{"mcversion": "26.4", "version": "67.0.4"}]

    @staticmethod
    def metadata(newest="67.0.5", updated="20261214185451"):
        versions = ["26.4-67.0.4", "26.4-" + newest, "26.4-67.0.4", "26.3-66.1.12",
                    "1.7.10_pre4-10.12.2.1149-prerelease", "1.7.10-10.13.4.1614-1.7.10", "1.13.2-25.0.1"]
        nodes = "".join(f"<version>{v}</version>" for v in versions)
        return (f"<metadata><groupId>net.minecraftforge</groupId><artifactId>forge</artifactId>"
                f"<versioning><versions>{nodes}</versions><lastUpdated>{updated}</lastUpdated></versioning></metadata>")

    def lookup(self, url, timeout):
        if url == loaders.FORGE_PROMOS:
            return {"promos": self.promos}
        self.assertIn("/forge/minecraft/", url)
        return self.rows

    def test_official_beats_stale_mirror_and_shares_index(self):
        result = sidecar.loader_versions("26.4", "forge")
        self.assertEqual(result["versions"], ["67.0.5", "67.0.4"])
        self.assertEqual(result["recommended"], "")
        self.assertEqual(sidecar.loader_versions("26.3", "forge")["recommended"], "66.1.12")
        self.assertEqual(loaders.available_versions_raw("1.13", "forge"), [])
        self.assertTrue(loaders.loader_game_supported("1.7.10_pre4", "forge"))
        self.assertEqual(loaders.available_versions("1.7.10", "forge"), ["10.13.4.1614-1.7.10"])
        self.xml.assert_called_once_with(loaders.FORGE_META, timeout=8)
        self.api.assert_called_once_with(loaders.FORGE_PROMOS, timeout=5)

    def test_force_updates_builds_and_recommendations_in_both_entry_points(self):
        self.assertEqual(loaders.available_versions("26.4", "forge")[0], "67.0.5")
        self.xml.return_value = self.metadata("67.0.10", "20261215185451")
        self.promos["26.4-recommended"] = "67.0.4"
        with patch.object(loaders, "loader_game_supported", return_value=False):
            result = sidecar.loader_support("26.4", force=True)["kinds"]["forge"]
        self.assertEqual(result["versions"], ["67.0.10", "67.0.4"])
        self.assertEqual(result["recommended"], "67.0.4")
        self.assertEqual(loaders.available_versions("26.4", "forge"), result["versions"])
        self.assertEqual(self.xml.call_count, 2)
        self.assertEqual(self.api.call_count, 2)

    def test_legacy_recommendation_preserves_maven_branch(self):
        self.promos["1.7.10-recommended"] = "10.13.4.1614"
        self.promos["26.4-recommended"] = "67.0.99"
        self.assertEqual(loaders.forge_catalog("1.7.10")["recommended"], "10.13.4.1614-1.7.10")
        self.assertEqual(loaders.forge_catalog("26.4")["recommended"], "")

    def test_expired_official_is_not_downgraded_or_renewed_on_error(self):
        with patch.object(loaders.time, "time", return_value=100):
            loaders.list_forge("26.4")
        before = self.path.read_bytes()
        self.xml.side_effect = TimeoutError()
        result = sidecar.loader_versions("26.4", "forge")
        self.assertEqual(result["versions"][0], "67.0.5")
        self.assertTrue(result["message"])
        self.assertEqual(before, self.path.read_bytes())
        self.xml.side_effect = None
        self.assertFalse(sidecar.loader_versions("26.4", "forge")["message"])
        self.assertEqual(self.xml.call_count, 3)

    def test_failed_lookup_is_retryable_and_mirror_never_cached_as_official(self):
        self.xml.side_effect = TimeoutError()
        self.rows = []
        self.assertFalse(sidecar.loader_versions("26.4", "forge")["ok"])
        self.rows = [{"mcversion": "26.4", "version": "67.0.4"}, {"mcversion": "26.3", "version": "66.1.12"}]
        fallback = sidecar.loader_versions("26.4", "forge")
        self.assertEqual(fallback["versions"], ["67.0.4"])
        self.assertTrue(fallback["message"])
        self.assertFalse(self.path.exists())
        self.xml.side_effect = None
        self.assertEqual(loaders.list_forge("26.4")[0], "67.0.5")

    def test_network_down_and_no_mirror_mode(self):
        self.api.side_effect = TimeoutError()
        self.xml.side_effect = TimeoutError()
        self.assertFalse(sidecar.loader_versions("26.4", "forge")["ok"])
        self.api.reset_mock()
        self.mirror.return_value = None
        with self.assertRaises(RuntimeError):
            loaders.loader_game_supported("26.4", "forge")
        self.api.assert_called_once_with(loaders.FORGE_PROMOS, timeout=5)

    def test_bad_or_older_index_cannot_overwrite_good_list(self):
        self.api.side_effect = TimeoutError()
        self.assertEqual(loaders.list_forge("26.4")[0], "67.0.5")
        before = self.path.read_bytes()
        for response in ("<html/>", "<bad", self.metadata("67.0.3", "20261210185451")):
            self.xml.return_value = response
            result = sidecar.loader_versions("26.4", "forge", force=True)
            self.assertTrue(result["message"])
            self.assertEqual(result["versions"][0], "67.0.5")
            self.assertEqual(before, self.path.read_bytes())

if __name__=='__main__':unittest.main(verbosity=2)
