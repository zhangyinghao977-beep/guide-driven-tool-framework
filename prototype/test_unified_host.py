import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unified_host import RuntimeRegistry,Publications,UnifiedHost
from capability_adapters import DemoAdapters
from carton_tool import register as register_carton

ROOT = Path(__file__).parent
SCENES = ROOT/"unified_scenes"
QUERY = {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}

class LoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        for name in ("00_query.json","01_routing.json","02_reservation.json"):
            self.add(name)
        self.runtime = RuntimeRegistry()
        self.adapters = DemoAdapters(self.runtime)
        self.grants = {"analyst":frozenset({"library.query","document.routing"}),
                       "alice":frozenset({"device.reservation","carton.convert"})}
        self.publications = Publications(self.directory,ROOT,self.runtime)
        self.host = UnifiedHost(self.runtime,self.publications,self.grants)
    def tearDown(self):
        self.adapters.close()
        self.tmp.cleanup()
    def add(self,name):
        (self.directory/name).write_bytes((SCENES/name).read_bytes())
    def convert(self):
        return self.host.dispatch("C","alice","纸箱数量换算",{"cartons":3})

    def test_query_routing_reservation_same_host(self):
        out = self.host.dispatch("Q","analyst","月度借阅查询",QUERY)
        self.assertEqual(out["rows"],[{"value":3}])
        out = self.host.dispatch("D","analyst","单据类别建议",{"lines":[{"field":"description","text":"Power adapter"}]})
        self.assertEqual(out["category"],"category.power")
        out = self.host.dispatch("R","alice","设备预约",{"slot":"09:00"})
        self.assertEqual(out["status"],"CONFIRMED")
        self.assertEqual([r["capability"] for r in self.host.audit],
                         ["library.query","document.routing","device.reservation"])

    def test_late_new_tool_in_same_host(self):
        old_host = self.host
        self.assertEqual(self.convert()["status"],"NOT_AVAILABLE")
        self.add("03_carton.json")
        self.assertEqual(self.convert()["status"],"NOT_AVAILABLE")
        self.assertEqual(self.host.dispatch("Q","analyst","月度借阅查询",QUERY)["rows"],[{"value":3}])
        register_carton(self.runtime)
        self.assertEqual(self.convert()["items"],36)
        self.assertIs(self.host,old_host)
        self.assertEqual(self.host.dispatch("Q2","analyst","月度借阅查询",QUERY)["rows"],[{"value":3}])

    def test_implementation_alone_not_published(self):
        register_carton(self.runtime)
        self.assertEqual(self.convert()["status"],"NOT_AVAILABLE")

    def test_publication_cannot_grant_capability(self):
        register_carton(self.runtime);self.add("03_carton.json")
        self.assertEqual(self.host.dispatch("C","analyst","纸箱数量换算",{"cartons":3})["status"],"NOT_AVAILABLE")

    def test_new_tool_input_and_audit(self):
        register_carton(self.runtime);self.add("03_carton.json")
        self.assertEqual(self.host.dispatch("C","alice","纸箱数量换算",{"cartons":-1})["status"],"NEEDS_CLARIFICATION")
        self.assertEqual(self.convert()["items"],36)
        audit = self.host.audit[-1]
        self.assertEqual(audit["knowledge_release"],"carton-example-v1")
        self.assertEqual(audit["trace"],(("convert","done"),))
        self.assertNotIn("items",audit["domain"])

    def test_duplicate_runtime_registration_rejected(self):
        with self.assertRaises(ValueError):
            register_carton(self.runtime);register_carton(self.runtime)

    def test_invalid_catalog_path_retains_previous(self):
        m=json.loads((SCENES/"03_carton.json").read_text(encoding="utf-8"))
        m["catalog"]="../carton_knowledge.json"
        (self.directory/"bad.json").write_text(json.dumps(m),encoding="utf-8")
        self.assertEqual(self.host.dispatch("Q","analyst","月度借阅查询",QUERY)["rows"],[{"value":3}])
        self.assertIn("catalog must be",self.publications.last_error)

    def test_catalog_release_mismatch_retains_previous(self):
        m=json.loads((SCENES/"00_query.json").read_text(encoding="utf-8"))
        m["release"]="wrong-release"
        (self.directory/"00_query.json").write_text(json.dumps(m),encoding="utf-8")
        self.assertEqual(self.host.dispatch("Q","analyst","月度借阅查询",QUERY)["rows"],[{"value":3}])
        self.assertIn("release",self.publications.last_error)

    def test_unknown_guide_binding_cannot_activate(self):
        m=json.loads((SCENES/"03_carton.json").read_text(encoding="utf-8"))
        m["capability"]="document.routing"
        (self.directory/"bad.json").write_text(json.dumps(m),encoding="utf-8")
        self.assertEqual(self.host.dispatch("Q","analyst","月度借阅查询",QUERY)["rows"],[{"value":3}])
        self.assertIn("no registered runtime binding",self.publications.last_error)

    def test_scene_removal_revokes_discovery(self):
        register_carton(self.runtime);self.add("03_carton.json")
        self.assertEqual(self.convert()["items"],36)
        (self.directory/"03_carton.json").unlink()
        self.assertEqual(self.convert()["status"],"NOT_AVAILABLE")

    def test_reservation_ignores_client_actor(self):
        out = self.host.dispatch("R","alice","设备预约",{"slot":"09:00","actor":"bob"})
        self.assertEqual(out["status"],"CONFIRMED")
        row = self.adapters.reservation_db.execute("SELECT actor FROM reservations WHERE operation_id='R'").fetchone()
        self.assertEqual(row,("alice",))

    def test_internal_registration_and_publication_receipts(self):
        self.assertEqual(self.runtime.registration_receipts[-1]["status"],"REGISTERED")
        before=self.publications.fingerprint
        self.add("03_carton.json")
        self.assertEqual(self.convert()["status"],"NOT_AVAILABLE")
        self.assertEqual(self.publications.publication_receipts[-1]["status"],"REJECTED")
        self.assertEqual(self.publications.publication_receipts[-1]["retained_snapshot"],before)
        register_carton(self.runtime)
        self.assertEqual(self.convert()["items"],36)
        self.assertEqual(self.runtime.registration_receipts[-1]["capability"],"carton.convert")
        self.assertEqual(self.publications.publication_receipts[-1]["status"],"ACTIVATED")

    def test_unavailable_audit_does_not_reveal_hidden_scene(self):
        self.convert()
        self.assertEqual(self.host.audit[-1],{"question_id":"C","status":"NOT_AVAILABLE"})

    def test_malformed_routing_request_stops_with_receipt(self):
        reply = self.host.dispatch("ERR","analyst","单据类别建议",{})
        self.assertEqual(reply, {"question_id":"ERR","status":"GUIDE_EXCEPTION","next_action":"manual_review"})
        self.assertEqual(self.host.audit[-1]["status"],"GUIDE_EXCEPTION")

    def test_routing_review_and_query_guard(self):
        result = self.host.dispatch("D","analyst","单据类别建议",
          {"lines":[{"field":"description","text":"Book repair"},{"field":"item_name","text":"Device repair"}]})
        self.assertEqual(result["status"],"NEEDS_REVIEW")
        self.assertEqual(self.host.dispatch("Q","alice","月度借阅查询",QUERY)["status"],"NOT_AVAILABLE")

if __name__=="__main__":
    unittest.main()
