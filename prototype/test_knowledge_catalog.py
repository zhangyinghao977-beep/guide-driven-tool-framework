import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from knowledge_catalog import load_catalog

ROOT = Path(__file__).parent
BASE = ROOT / "query_graph_v2.json"
PATCH = ROOT / "query_graph_v3.json"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / BASE.name
        self.patch = Path(self.tmp.name) / PATCH.name
        self.base.write_bytes(BASE.read_bytes())
        self.patch.write_bytes(PATCH.read_bytes())

    def alter_patch(self, **values):
        p = json.loads(self.patch.read_bytes())
        p.update(values)
        self.patch.write_text(json.dumps(p), encoding="utf-8")

    def test_expanded_snapshot_matches_previous_canonical_digest(self):
        expanded = load_catalog(self.patch)
        canonical = json.dumps(expanded, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode()
        self.assertEqual(hashlib.sha256(canonical).hexdigest(),
                         "31301e440e9de62c99bde5a1e66d475b91c4aa0a8d575e1428425ff8511271e0")
        self.assertEqual(len(expanded["objects"]), 41)
        self.assertEqual(len(expanded["edges"]), 47)

    def test_changed_base_bytes_rejected(self):
        self.base.write_bytes(self.base.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            load_catalog(self.patch)

    def test_overwrite_and_duplicate_edge_rejected(self):
        original = json.loads(self.patch.read_bytes())
        self.alter_patch(objects={"table.loans": {"kind": "table"}})
        with self.assertRaisesRegex(ValueError, "overwrite"):
            load_catalog(self.patch)
        self.alter_patch(objects=original["objects"], edges=load_catalog(self.base)["edges"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load_catalog(self.patch)

    def test_invalid_base_does_not_replace_active_publication(self):
        from unified_host import RuntimeRegistry, Publications, UnifiedHost
        from capability_adapters import DemoAdapters
        scene_dir = Path(self.tmp.name) / "scenes"
        scene_dir.mkdir()
        (scene_dir / "00_query.json").write_bytes(
            (ROOT / "unified_scenes" / "00_query.json").read_bytes())
        runtime = RuntimeRegistry()
        adapters = DemoAdapters(runtime)
        self.addCleanup(adapters.close)
        publications = Publications(scene_dir, self.tmp.name, runtime)
        before = publications.active
        self.base.write_bytes(self.base.read_bytes() + b"\n")
        self.assertFalse(publications.refresh())
        self.assertIs(publications.active, before)
        host = UnifiedHost(runtime, publications, {"analyst": frozenset({"library.query"})})
        out = host.dispatch("Q", "analyst", "月度借阅查询",
                            {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"})
        self.assertEqual(out["rows"], [{"value": 3}])

    def test_wrong_release_and_path_rejected(self):
        self.alter_patch(base_release="wrong")
        with self.assertRaisesRegex(ValueError, "release"):
            load_catalog(self.patch)
        self.alter_patch(base="../" + BASE.name)
        with self.assertRaisesRegex(ValueError, "basename"):
            load_catalog(self.patch)


if __name__ == "__main__":
    unittest.main()
