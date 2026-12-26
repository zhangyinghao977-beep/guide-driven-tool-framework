import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from scenario_registry import Registry, Host, CAPABILITY_GRANTS
from query_extensions import fixture, EXT_GRANTS
from graph_query import QueryService, client_order

PUBLISHED = Path(__file__).with_name("published_scenes")

class AutomaticSceneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        (self.directory / "00_monthly.json").write_bytes((PUBLISHED / "00_monthly.json").read_bytes())
        self.new = json.loads((PUBLISHED / "10_north_returns.json").read_text(encoding="utf-8"))
        self.db = fixture()
        self.registry = Registry(self.directory)
        self.host = Host(self.db, self.registry)
        self.req = {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def publish(self, value=None, file="10_north_returns.json"):
        (self.directory / file).write_text(json.dumps(self.new if value is None else value, ensure_ascii=False),
                                           encoding="utf-8")

    def run_scene(self, alias="北馆归还核对", actor="analyst"):
        return self.host.dispatch("Q", actor, alias, self.req)

    def test_new_scene_same_host_no_dispatcher_change(self):
        old_host = self.host
        self.assertEqual(self.run_scene("月度借阅查询")["rows"], [{"value": 3}])
        self.assertEqual(self.run_scene()["status"], "NOT_AVAILABLE")
        self.publish()
        self.assertEqual(self.run_scene()["rows"], [{"value": 1}])
        self.assertIs(self.host, old_host)
        self.assertEqual(self.run_scene("月度借阅查询")["rows"], [{"value": 3}])

    def test_added_scope_rule_indexed(self):
        self.publish()
        self.run_scene()
        refs = self.registry.graph.requirements("metric.returned_count","dimension.total",
                                               scenario="scenario.north_returns")
        self.assertIn("rule.north_only", refs["predicate"])
        self.assertIn("rule.returned_status", refs["predicate"])

    def test_remove_scene_removes_discovery(self):
        self.publish()
        self.assertEqual(self.run_scene()["status"], "CONFIRMED")
        (self.directory/"10_north_returns.json").unlink()
        self.assertEqual(self.run_scene()["status"], "NOT_AVAILABLE")
        self.assertEqual(self.run_scene("月度借阅查询")["rows"], [{"value": 3}])

    def test_scope_not_granted_by_registration(self):
        self.publish()
        no_cap = Host(self.db, self.registry, capability_grants={})
        self.assertEqual(no_cap.dispatch("Q","analyst","北馆归还核对",self.req)["status"],"NOT_AVAILABLE")
        self.assertEqual(self.run_scene(actor="unknown")["status"],"NOT_AVAILABLE")

    def test_existing_field_permissions_still_apply(self):
        self.publish()
        from dataclasses import replace
        grants = {**EXT_GRANTS, "analyst": replace(EXT_GRANTS["analyst"], fields=EXT_GRANTS["analyst"].fields-{"field.loans.status"})}
        host = Host(self.db, self.registry, grants=grants)
        self.assertEqual(host.dispatch("Q","analyst","北馆归还核对",self.req)["status"],"DENIED")

    def test_scene_rules_can_restrict_candidate_set(self):
        self.publish()
        req = {**self.req,"metric_term":"借阅笔数"}
        result = self.host.dispatch("Q","analyst","北馆归还核对",req)
        self.assertEqual(result["status"],"NEEDS_CLARIFICATION")
        self.assertEqual(self.host.dispatch("Q","analyst","月度借阅查询",req)["rows"],[{"value":5}])

    def test_unknown_tool_rejected_before_activation(self):
        spec = copy.deepcopy(self.new)
        spec["objects"]["guide.unbound"] = {
            "kind":"guide","guide_type":"main","entry":"x","includes":[],
            "nodes":{"x":{"tool":"tool.unbound","next":{"done":"end"}}},
            "terminals":{"end":["DONE",None]}}
        spec["objects"]["tool.unbound"] = {"kind":"tool","inputs":[],"outputs":{"done":[]}}
        for edge in spec["edges"]:
            if edge["relation"] == "entry_guide":
                edge["to"] = "guide.unbound"
        self.publish(spec)
        self.assertEqual(self.run_scene()["status"],"NOT_AVAILABLE")
        self.assertIn("no registered runtime binding",self.registry.last_error)
        self.assertEqual(self.run_scene("月度借阅查询")["rows"],[{"value":3}])

    def test_duplicate_catalog_identity_rejected(self):
        spec = copy.deepcopy(self.new)
        spec["objects"]["field.loans.status"] = {"kind":"field","physical":"changed"}
        self.publish(spec)
        self.assertEqual(self.run_scene()["status"],"NOT_AVAILABLE")
        self.assertIn("overwrite", self.registry.last_error)

    def test_cannot_rewire_existing_object(self):
        spec = copy.deepcopy(self.new)
        spec["edges"].append({"from":"scenario.monthly","relation":"requires_rule","to":"rule.north_only"})
        self.publish(spec)
        self.assertEqual(self.run_scene()["status"],"NOT_AVAILABLE")
        self.assertEqual(self.run_scene("月度借阅查询")["rows"],[{"value":3}])
        self.assertIn("existing object's relations",self.registry.last_error)

    def test_failed_registration_preserves_snapshot(self):
        self.publish()
        self.assertEqual(self.run_scene()["rows"],[{"value":1}])
        before = self.registry.fingerprint
        (self.directory/"99_invalid.json").write_text("{broken",encoding="utf-8")
        self.assertEqual(self.run_scene()["rows"],[{"value":1}])
        self.assertEqual(self.registry.fingerprint,before)
        self.assertIsNotNone(self.registry.last_error)

    def test_same_version_not_rebuilt(self):
        self.publish()
        self.run_scene()
        g = self.registry.graph
        self.run_scene()
        self.assertIs(self.registry.graph,g)

    def test_unapproved_capability_not_registered(self):
        spec = copy.deepcopy(self.new)
        spec["capability"]="unapproved.write"
        self.publish(spec)
        self.assertEqual(self.run_scene()["status"],"NOT_AVAILABLE")
        self.assertIn("unregistered executable capability",self.registry.last_error)

    def test_stale_work_order_after_publication(self):
        graph = self.registry.graph
        order = client_order("Q",self.req,graph)
        self.publish()
        self.run_scene()
        service = QueryService(self.db,self.registry.graph,grants=EXT_GRANTS)
        self.assertEqual(service.query("Q",self.req,order,"analyst")["status"],"WORK_ORDER_REJECTED")

    def test_direct_service_cannot_bypass_scene_grant(self):
        self.publish()
        self.run_scene()
        graph = self.registry.graph
        order = client_order("Q",self.req,graph,scenario="scenario.north_returns")
        service = QueryService(self.db,graph,grants=EXT_GRANTS)
        self.assertEqual(service.query("Q",self.req,order,"analyst",scenario="scenario.north_returns")["status"],"DENIED")

    def test_new_guide_cannot_bypass_execution_gate(self):
        # New trusted test manifest tries a structurally valid but incomplete flow.
        spec = copy.deepcopy(self.new)
        spec["objects"]["guide.no_precheck"] = {"kind":"guide", "guide_type":"main", "entry":"prepare",
            "includes":[], "nodes":{
            "prepare":{"tool":"tool.prepare","next":{"ready":"inspect"}},
            "inspect":{"tool":"tool.inspect","next":{"accepted":"plan","clarify":"review","reject":"review","conflict":"review"}},
            "plan":{"tool":"tool.plan","next":{"proposed":"execute"}},
            "execute":{"tool":"tool.execute","next":{"done":"done","timeout":"review"}}},
            "terminals":{"done":["CONFIRMED",None],"review":["NEEDS_REVIEW","manual_review"]}}
        for edge in spec["edges"]:
            if edge["relation"] == "entry_guide":
                edge["to"] = "guide.no_precheck"
        self.publish(spec)
        from dataclasses import replace
        grants = {**EXT_GRANTS, "analyst": replace(EXT_GRANTS["analyst"], fields=EXT_GRANTS["analyst"].fields-{"field.loans.status"})}
        host = Host(self.db,self.registry,grants=grants)
        result = host.dispatch("Q","analyst","北馆归还核对",self.req)
        self.assertEqual(result["status"],"GUIDE_EXCEPTION")
        self.assertIsNone(host.audit[-1]["sql"])

    def test_no_execute_no_confirmed_result(self):
        spec = copy.deepcopy(self.new)
        spec["objects"]["guide.fake_complete"] = {"kind":"guide", "guide_type":"main", "entry":"prepare",
            "includes":[], "nodes":{"prepare":{"tool":"tool.prepare","next":{"ready":"done"}}},
            "terminals":{"done":["CONFIRMED",None]}}
        for edge in spec["edges"]:
            if edge["relation"] == "entry_guide":
                edge["to"] = "guide.fake_complete"
        self.publish(spec)
        result = self.run_scene()
        self.assertEqual(result["status"],"GUIDE_EXCEPTION")
        self.assertNotIn("rows",result)

    def test_shared_registry_keeps_host_execution_dependencies_separate(self):
        from dataclasses import replace
        from unified_host import Publications, UnifiedHost
        self.assertIsInstance(self.registry, Publications)
        self.assertIsInstance(self.host._host, UnifiedHost)
        self.assertIs(self.host._host.publications,self.registry)
        other_db=fixture()
        self.addCleanup(other_db.close)
        other_db.execute("PRAGMA query_only=OFF")
        other_db.execute("INSERT INTO loans VALUES (999,1,'North','2026-01','returned','2026-01-10','fixture-extra')")
        other_db.commit()
        other_db.execute("PRAGMA query_only=ON")
        other_grants=dict(EXT_GRANTS)
        other=Host(other_db,self.registry,grants=other_grants)
        self.assertEqual(self.run_scene("月度借阅查询")["rows"],[{"value":3}])
        self.assertEqual(other.dispatch("Q","analyst","月度借阅查询",self.req)["rows"],[{"value":4}])
        other_grants["analyst"]=replace(other_grants["analyst"],
            fields=other_grants["analyst"].fields-{"field.loans.status"})
        self.assertEqual(other.dispatch("Q","analyst","月度借阅查询",self.req)["status"],"DENIED")
        self.assertIsNone(other.audit[-1]["sql"])
        self.assertEqual(self.run_scene("月度借阅查询")["rows"],[{"value":3}])
        self.assertIsNone(self.registry._execution.get())

    def test_context_cleared_even_when_dispatch_raises(self):
        from unittest.mock import patch
        with patch.object(self.host._host,"dispatch",side_effect=RuntimeError("fixture failure")):
            with self.assertRaises(RuntimeError):
                self.run_scene("月度借阅查询")
        self.assertIsNone(self.registry._execution.get())
        self.assertEqual(self.run_scene("月度借阅查询")["rows"],[{"value":3}])

    def test_legacy_empty_directory_and_pinned_base_remain_supported(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from knowledge_catalog import load_catalog
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            base=tmp/"base.json"
            raw=load_catalog(PUBLISHED.parent/"query_graph_v3.json")
            base.write_text(json.dumps(raw),encoding="utf-8")
            pub=tmp/"pub";pub.mkdir()
            old=Registry(pub,base_path=base)
            host=Host(self.db,old)
            self.assertEqual(old.scenes,{})
            self.assertEqual(old.graph.objects,raw["objects"])
            self.assertEqual(host.dispatch("Q","analyst","月度借阅查询",self.req)["status"],"NOT_AVAILABLE")
            base.write_text("{}",encoding="utf-8")
            (pub/"00_monthly.json").write_bytes((PUBLISHED/"00_monthly.json").read_bytes())
            self.assertEqual(host.dispatch("Q","analyst","月度借阅查询",self.req)["rows"],[{"value":3}])
            (pub/"00_monthly.json").unlink()
            self.assertEqual(host.dispatch("Q","analyst","月度借阅查询",self.req)["status"],"NOT_AVAILABLE")
            self.assertEqual(old.graph.objects,raw["objects"])

    def test_duplicate_alias_is_not_silent_preference(self):
        spec = copy.deepcopy(self.new)
        spec["aliases"]=["月度借阅查询"]
        self.publish(spec)
        self.assertEqual(self.run_scene("月度借阅查询")["status"],"NEEDS_CLARIFICATION")

if __name__ == "__main__":
    unittest.main()
