import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unified_host import RuntimeRegistry,Publications,UnifiedHost
from capability_adapters import DemoAdapters
from carton_tool import register as register_carton
from receiving_tool import register as register_receiving

ROOT=Path(__file__).parent
class ReceivingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.p=Path(self.tmp.name)
        for name in ("00_query.json","01_routing.json","03_carton.json"):
            (self.p/name).write_bytes((ROOT/"unified_scenes"/name).read_bytes())
        self.runtime=RuntimeRegistry()
        self.adapters=DemoAdapters(self.runtime)
        register_carton(self.runtime)
        self.grants={"analyst":frozenset({"library.query"}),"warehouse":frozenset({"receiving.review","document.routing","carton.convert"})}
        self.host=UnifiedHost(self.runtime,Publications(self.p,ROOT,self.runtime),self.grants)
        self.req={"lines":[{"field":"description","text":"Power adapter"}],"cartons":3,"declared_items":36}

    def tearDown(self):
        self.adapters.close();self.tmp.cleanup()

    def publish(self,bind=True):
        (self.p/"04_receiving.json").write_bytes((ROOT/"fixtures/receiving_scene.json").read_bytes())
        if bind: register_receiving(self.runtime,lambda:self.host)
    def receive(self,request=None):
        return self.host.dispatch("R","warehouse","入库资料核对",self.req if request is None else request)
    def old_query(self):
        return self.host.dispatch("Q","analyst","月度借阅查询",{"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"})

    def test_same_host_late_publication_and_composed_receipts(self):
        self.assertEqual(self.old_query()["rows"],[{"value":3}])
        self.assertEqual(self.receive()["status"],"NOT_AVAILABLE")
        self.publish(bind=False)
        self.assertEqual(self.receive()["status"],"NOT_AVAILABLE")
        register_receiving(self.runtime,lambda:self.host)
        out=self.receive()
        self.assertEqual(out,{"question_id":"R","status":"READY_FOR_RECEIVING_REVIEW",
            "next_action":"human_receiving_confirmation","category":"category.power","verified_items":36})
        ids=[a["question_id"] for a in self.host.audit[-3:]]
        self.assertEqual(ids,["R:routing","R:carton","R"])
        self.assertEqual(self.host.audit[-1]["domain"]["child_question_ids"],("R:routing","R:carton"))
        self.assertEqual(self.old_query()["rows"],[{"value":3}])

    def test_quantity_mismatch_and_invalid_input(self):
        self.publish()
        out=self.receive({**self.req,"declared_items":35})
        self.assertEqual((out["status"],out["next_action"]),("NEEDS_REVIEW","reconcile_quantities"))
        self.assertNotIn("verified_items",out)
        self.assertEqual(self.receive({**self.req,"cartons":True})["status"],"NEEDS_CLARIFICATION")

    def test_category_ambiguity_prevents_second_tool(self):
        self.publish()
        out=self.receive({**self.req,"lines":[{"field":"description","text":"Power adapter and Book repair"}]})
        self.assertEqual(out["next_action"],"review_classification")
        self.assertEqual(self.host.audit[-1]["domain"]["child_question_ids"],("R:routing",))

    def test_child_grants_remain_independent(self):
        self.publish()
        self.grants["warehouse"]=frozenset({"receiving.review","document.routing"})
        out=self.receive()
        self.assertEqual((out["status"],out["next_action"]),("NEEDS_REVIEW","review_conversion"))
        self.assertNotIn("verified_items",out)
        self.assertEqual(self.host.audit[-2],{"question_id":"R:carton","status":"NOT_AVAILABLE"})

    def test_changed_reference_snapshot_stops_next_child(self):
        self.publish()
        original=self.host.dispatch_pinned
        def child(*args):
            out=original(*args)
            if args[2]=="routing":
                path=self.p/"00_query.json"
                m=json.loads(path.read_text())
                m["aliases"].append("new alias")
                path.write_text(json.dumps(m))
            return out
        self.host.dispatch_pinned=child
        out=self.receive()
        self.assertEqual((out["status"],out["next_action"]),("NEEDS_REVIEW","refresh_knowledge"))
        self.assertNotIn("verified_items",out)
        self.assertEqual(self.host.audit[-2]["status"],"NEEDS_REVIEW")

    def test_direct_child_address_rejects_wrong_capability(self):
        self.publish()
        self.host.publications.refresh()
        snap=self.host.publications.fingerprint
        out=self.host.dispatch_pinned("X","warehouse","carton","document.routing",snap,{"cartons":3})
        self.assertEqual(out["status"],"NOT_AVAILABLE")
        self.assertNotIn("items",out)

    def test_internal_scene_is_only_addressable_by_trusted_parent(self):
        self.publish()
        path=self.p/"01_routing.json"
        manifest=json.loads(path.read_text())
        manifest["visibility"]="internal"
        path.write_text(json.dumps(manifest))
        q=self.host.begin("warehouse","direct","单据类别建议",{"lines":self.req["lines"]})
        self.assertEqual(self.host.execute_request("warehouse",q)["status"],"NOT_AVAILABLE")
        self.assertEqual(self.receive()["status"],"READY_FOR_RECEIVING_REVIEW")
        self.grants["warehouse"]-=frozenset({"document.routing"})
        self.assertEqual(self.receive()["status"],"NEEDS_REVIEW")
        old=self.host.publications.fingerprint
        manifest["visibility"]="unsupported"
        path.write_text(json.dumps(manifest))
        self.assertFalse(self.host.publications.refresh())
        self.assertEqual(self.host.publications.fingerprint,old)

if __name__=="__main__":
    unittest.main()

