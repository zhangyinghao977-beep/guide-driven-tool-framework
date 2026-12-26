"""Exercise old additive manifests through the generic publication/runtime path."""
import copy
from dataclasses import replace
import json
import itertools
from collections import Counter
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from capability_adapters import DemoAdapters
from graph_query import client_order, QueryService
from knowledge_catalog import load_catalog
from query_extensions import EXT_GRANTS
from unified_host import AdditiveSource, Publications, RuntimeRegistry, UnifiedHost

ROOT = Path(__file__).parent
QUERY = {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}
NORTH = "北馆归还核对"
MONTH = "月度借阅查询"
INACTIVE = "停用书目归还核对"
SOURCES = {"library.query.read": AdditiveSource("query_graph_v3.json", "library.query")}


class UnifiedAdditiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.rt = RuntimeRegistry()
        self.grants = dict(EXT_GRANTS)
        self.adapters = DemoAdapters(self.rt, query_grants=self.grants)
        self.addCleanup(self.adapters.close)
        self.full("00_query.json")
        self.full("01_routing.json")
        self.pub = Publications(self.directory, ROOT, self.rt, additive_sources=SOURCES)
        self.host = UnifiedHost(self.rt, self.pub, {
            "analyst": frozenset({"library.query","document.routing"}),
            "north_reader": frozenset({"library.query"}),
            "legacy_only": frozenset({"library.query.read"}),
        })
        self.north = json.loads((ROOT/"published_scenes/10_north_returns.json").read_text(encoding="utf-8"))
        self.inactive = json.loads((ROOT/"fixtures/inactive_returns.json").read_text(encoding="utf-8"))

    def full(self, name):
        (self.directory/name).write_bytes((ROOT/"unified_scenes"/name).read_bytes())

    def put(self, value, name="10_north_returns.json"):
        (self.directory/name).write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")

    def dispatch(self, term=NORTH, actor="analyst", req=QUERY):
        return self.host.dispatch("Q",actor,term,req)

    def test_full_and_additive_coexist_in_same_host(self):
        original = self.host
        self.assertEqual(self.dispatch(MONTH)["rows"],[{"value":3}])
        self.assertEqual(self.dispatch()["status"],"NOT_AVAILABLE")
        self.put(self.north)
        self.assertEqual(self.dispatch()["rows"],[{"value":1}])
        self.assertEqual(self.dispatch(MONTH)["rows"],[{"value":3}])
        self.assertIs(self.host,original)
        self.assertEqual(self.host.dispatch("D","analyst","单据类别建议",
                          {"lines":[{"field":"description","text":"Power adapter"}]})["category"],"category.power")
        self.assertEqual(self.pub.active["north_returns"][0]["capability"],"library.query")

    def test_additive_removal_and_invalid_publication_retain_prior_head(self):
        self.put(self.north)
        self.assertEqual(self.dispatch()["rows"],[{"value":1}])
        before=self.pub.active
        key=self.pub.fingerprint
        broken=copy.deepcopy(self.north)
        broken["edges"].append({"from":"scenario.monthly","relation":"requires_rule","to":"rule.north_only"})
        self.put(broken)
        self.assertEqual(self.dispatch()["rows"],[{"value":1}])
        self.assertIs(self.pub.active,before)
        self.assertEqual(self.pub.fingerprint,key)
        self.assertIn("existing object's relations",self.pub.last_error)
        self.assertEqual(self.pub.publication_receipts[-1]["status"],"REJECTED")
        (self.directory/"10_north_returns.json").unlink()
        self.assertEqual(self.dispatch()["status"],"NOT_AVAILABLE")
        self.assertEqual(self.dispatch(MONTH)["rows"],[{"value":3}])

    def test_no_mapping_no_grant_and_wrong_base_or_duplicate(self):
        self.put(self.north)
        # The identical legacy-capability string grants nothing in the new Host.
        self.assertEqual(self.dispatch(actor="legacy_only")["status"],"NOT_AVAILABLE")
        self.assertEqual(self.dispatch(actor="unknown")["status"],"NOT_AVAILABLE")
        with self.assertRaisesRegex(ValueError,"invalid initial publications"):
            Publications(self.directory,ROOT,self.rt)
        for change,reason in [
            ({"base_release":"wrong"},"base version"),
            ({"capability":"unapproved.write"},"unregistered additive source"),
            ({"objects":{**self.north["objects"],"field.loans.status":{"kind":"field"}}},"overwrite"),
            ({"scene_id":"query"},"invalid scene identity"),
        ]:
            self.put({**self.north,**change})
            self.assertEqual(self.dispatch()["rows"],[{"value":1}])
            self.assertIn(reason,self.pub.last_error)

    def test_additive_rule_does_not_grant_metric_or_field_access(self):
        self.put(self.north)
        self.put(self.inactive,"20_inactive_returns.json")
        self.assertEqual(self.dispatch(INACTIVE)["status"],"DENIED")
        self.assertIsNone(self.host.audit[-1]["domain"]["sql"])
        self.grants["analyst"]=replace(self.grants["analyst"],
             metrics=self.grants["analyst"].metrics|{"metric.inactive_returned"})
        self.assertEqual(self.dispatch(INACTIVE)["rows"],[{"value":1}])
        self.assertEqual(self.dispatch(INACTIVE,"north_reader")["status"],"DENIED")
        self.assertIsNone(self.host.audit[-1]["domain"]["sql"])
        self.grants["analyst"]=replace(self.grants["analyst"],
            fields=self.grants["analyst"].fields-{"field.loans.status"})
        self.assertEqual(self.dispatch()["status"],"DENIED")
        self.assertIsNone(self.host.audit[-1]["domain"]["sql"])

    def test_conflicting_new_relation_stops_combined_publication(self):
        self.put(self.north)
        self.put(self.inactive,"20_inactive_returns.json")
        self.grants["analyst"]=replace(self.grants["analyst"],
            metrics=self.grants["analyst"].metrics|{"metric.inactive_returned"})
        self.assertEqual(self.dispatch(INACTIVE)["rows"],[{"value":1}])
        before=self.pub.active
        self.assertIs(before["north_returns"][1],before["inactive_returns"][1])
        altered=copy.deepcopy(self.inactive)
        altered["edges"].append({"from":"join.loan_inactive_book","relation":"requires_rule","to":"rule.active_book"})
        self.put(altered,"20_inactive_returns.json")
        self.assertEqual(self.dispatch(INACTIVE)["rows"],[{"value":1}])
        self.assertIs(self.pub.active,before)
        self.assertIn("incompatible mandatory predicates",self.pub.last_error)

    def test_old_alias_ambiguity_and_snapshot_pinning(self):
        self.put(self.north)
        self.assertEqual(self.dispatch()["rows"],[{"value":1}])
        before=self.pub.fingerprint
        graph=self.pub.active["north_returns"][1]
        order=client_order("Q",QUERY,graph,"scenario.north_returns")
        self.put(self.inactive,"20_inactive_returns.json")
        self.assertEqual(self.dispatch()["rows"],[{"value":1}])
        self.assertEqual(self.host.dispatch_pinned("Q","analyst","north_returns","library.query",before,QUERY)["status"],"NEEDS_REVIEW")
        service=QueryService(self.adapters.query_db,self.pub.active["north_returns"][1],
                             grants=self.grants,allowed_scenarios={"scenario.north_returns"})
        stale=service.query("Q",QUERY,order,"analyst",scenario="scenario.north_returns")
        self.assertEqual(stale["status"],"WORK_ORDER_REJECTED")
        self.assertIsNone(service.audit[-1]["sql"])
        self.put({**self.north,"aliases":[MONTH]})
        self.assertEqual(self.dispatch(MONTH)["status"],"NEEDS_CLARIFICATION")
        self.assertNotIn("domain",self.host.audit[-1])

    def test_unknown_tool_and_fake_success_cannot_escape_execution_contract(self):
        spec=copy.deepcopy(self.north)
        spec["objects"]["guide.unbound"]={"kind":"guide","guide_type":"main","entry":"x","includes":[],
            "nodes":{"x":{"tool":"tool.unbound","next":{"done":"end"}}},"terminals":{"end":["CONFIRMED",None]}}
        spec["objects"]["tool.unbound"]={"kind":"tool","inputs":[],"outputs":{"done":[]}}
        for e in spec["edges"]:
            if e["relation"]=="entry_guide":e["to"]="guide.unbound"
        self.put(spec)
        self.assertEqual(self.dispatch()["status"],"NOT_AVAILABLE")
        self.assertIn("no registered runtime binding",self.pub.last_error)
        spec=copy.deepcopy(self.north)
        spec["objects"]["guide.fake_complete"]={"kind":"guide","guide_type":"main","entry":"prepare",
            "includes":[],"nodes":{"prepare":{"tool":"tool.prepare","next":{"ready":"done"}}},
            "terminals":{"done":["CONFIRMED",None]}}
        for e in spec["edges"]:
            if e["relation"]=="entry_guide":e["to"]="guide.fake_complete"
        self.put(spec)
        reply=self.dispatch()
        self.assertEqual(reply["status"],"GUIDE_EXCEPTION")
        self.assertNotIn("rows",reply)
        self.assertIsNone(self.host.audit[-1]["domain"]["sql"])

    def test_legacy_receipts_and_sql_gate_match_registered_query_matrix(self):
        from scenario_registry import Registry, Host
        from query_extensions import fixture
        # Use only the old scene declarations for the matched comparison, not
        # a duplicate full monthly alias. Same data and independent grants.
        (self.directory/"00_query.json").unlink()
        self.put(json.loads((ROOT/"published_scenes/00_monthly.json").read_text(encoding="utf-8")),
                 "00_monthly.json")
        self.put(self.north)
        self.put(self.inactive,"20_inactive_returns.json")
        (self.directory/"01_routing.json").unlink()
        self.grants["analyst"]=replace(self.grants["analyst"],
            metrics=self.grants["analyst"].metrics|{"metric.inactive_returned"})
        self.host.capability_grants["north_note_reader"]=frozenset({"library.query"})
        db=fixture()
        self.addCleanup(db.close)
        legacy=Host(db,Registry(self.directory),grants=self.grants)
        counts=Counter()
        for i,(scene,metric,dim,actor,month) in enumerate(itertools.product(
                (MONTH,NORTH,INACTIVE),
                ("借阅笔数","归还笔数","曾催还的借阅笔数","曾催还且归还的借阅笔数","借阅","不可识别"),
                ("总计","类别","分馆"),("analyst","north_reader","north_note_reader","unknown"),
                ("2026-01","2026-02"))):
            req={"metric_term":metric,"dimension_term":dim,"month":month}
            before=len(legacy.audit)
            expected=legacy.dispatch(str(i),actor,scene,req)
            observed=self.host.dispatch(str(i),actor,scene,req)
            old_sql=legacy.audit[-1].get("sql") if len(legacy.audit)>before else None
            new_sql=self.host.audit[-1].get("domain",{}).get("sql")
            self.assertEqual((observed,bool(new_sql)),(expected,bool(old_sql)),(scene,req,actor))
            counts[observed["status"]]+=1
        self.assertEqual(counts,{"CONFIRMED":70,"NOT_AVAILABLE":108,"DENIED":32,"NEEDS_CLARIFICATION":222})

    def test_scale_one_graph_per_additive_group(self):
        n=int(os.environ.get("GUIDE_SCENE_SCALE","30"))
        self.assertGreater(n,0)
        base=load_catalog(ROOT/"query_graph_v3.json")
        for i in range(n):
            patch=copy.deepcopy(self.north)
            sid=f"scenario.scale_{i:04}"
            rule=f"rule.scale_{i:04}"
            mapping={"scenario.north_returns":sid,"rule.north_only":rule}
            patch.update(scene_id=f"scale_{i:04}",aliases=[f"scale:{i}"],scenario=sid)
            patch["objects"]={mapping[k]:v for k,v in patch["objects"].items()}
            for e in patch["edges"]:
                for key in ("from","to"):e[key]=mapping.get(e[key],e[key])
            self.put(patch,f"scale_{i:04}.json")
        self.assertTrue(self.pub.refresh(),self.pub.last_error)
        active=[self.pub.active[f"scale_{i:04}"] for i in range(n)]
        self.assertEqual(len({id(g) for _,g in active}),1)
        g=active[0][1]
        self.assertEqual(len(g.objects),len(base["objects"])+2*n)
        for k,node in base["objects"].items():
            self.assertEqual(g.objects[k],node)
        # First validate every published scenario; sample runtime results only
        # afterwards. This is scene-count scale, not physical table-count scale.
        for i,(m,g) in enumerate(active):
            refs=g.requirements("metric.returned_count","dimension.total",m["context"]["scenario"])
            self.assertIn(f"rule.scale_{i:04}",refs["predicate"])
        for i in sorted({0,n//4,n//2,3*n//4,n-1}):
            self.assertEqual(self.dispatch(f"scale:{i}")["rows"],[{"value":1}])
        self.assertEqual(self.dispatch(MONTH)["rows"],[{"value":3}])
        self.assertEqual(self.dispatch("missing-scale")["status"],"NOT_AVAILABLE")
        # Compatibility callers use the same publisher and dispatcher at the
        # same scale, but retain the original additive-only source vocabulary.
        from scenario_registry import Registry, Host
        from query_extensions import fixture
        import shutil
        with TemporaryDirectory() as legacy_dir:
            legacy_dir=Path(legacy_dir)
            shutil.copy2(ROOT/"published_scenes/00_monthly.json",legacy_dir/"00_monthly.json")
            for path in self.directory.glob("scale_*.json"):
                shutil.copy2(path,legacy_dir/path.name)
            registry=Registry(legacy_dir)
            db=fixture()
            try:
                legacy=Host(db,registry)
                self.assertEqual(len(registry.active),n+1)
                self.assertEqual(len({id(graph) for _,graph in registry.active.values()}),1)
                self.assertEqual(registry.graph.objects,g.objects)
                for i in sorted({0,n//4,n//2,3*n//4,n-1}):
                    self.assertEqual(legacy.dispatch("Q","analyst",f"scale:{i}",QUERY)["rows"],[{"value":1}])
                self.assertEqual(legacy.dispatch("Q","analyst",MONTH,QUERY)["rows"],[{"value":3}])
            finally:
                db.close()



if __name__=="__main__":
    unittest.main()
