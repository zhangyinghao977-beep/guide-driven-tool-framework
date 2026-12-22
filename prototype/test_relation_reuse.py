"""Add a new relationship/rule by direct references; never rewrite old knowledge."""
import copy
import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from scenario_registry import Registry, Host
from query_extensions import fixture, EXT_GRANTS

HERE=Path(__file__).parent
OLD="月度借阅查询"
NEW="停用书目归还核对"
METRIC="metric.inactive_returned"

class RelationReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.directory=Path(self.tmp.name)
        (self.directory/"00_monthly.json").write_bytes((HERE/"published_scenes/00_monthly.json").read_bytes())
        self.spec=json.loads((HERE/"fixtures/inactive_returns.json").read_text(encoding="utf-8"))
        self.reg=Registry(self.directory)
        self.db=fixture()
        self.host=Host(self.db,self.reg,grants=dict(EXT_GRANTS))
        self.req={"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def publish(self,spec=None):
        (self.directory/"20_inactive_returns.json").write_text(
            json.dumps(self.spec if spec is None else spec,ensure_ascii=False),encoding="utf-8")

    def run_scene(self,scene,actor="analyst",req=None):
        return self.host.dispatch("q",actor,scene,dict(self.req if req is None else req))

    def grant(self):
        grant=self.host.grants["analyst"]
        self.host.grants["analyst"]=replace(grant,metrics=grant.metrics|{METRIC})

    def test_reuse_then_permission_and_same_host(self):
        old_graph=self.reg.graph
        old_objects=copy.deepcopy(old_graph.objects)
        old_out=copy.deepcopy(dict(old_graph.out))
        old_refs=old_graph.requirements("metric.returned_count","dimension.category")
        old_total=self.run_scene(OLD)
        old_category=self.run_scene(OLD,req={**self.req,"dimension_term":"类别"})
        self.assertEqual(old_total["rows"],[{"value":3}])
        self.assertEqual(self.run_scene(NEW)["status"],"NOT_AVAILABLE")
        self.publish()
        # Publication reuses the table/field definitions, but cannot grant the new metric.
        self.assertEqual(self.run_scene(NEW)["status"],"DENIED")
        self.assertIsNone(self.host.audit[-1]["sql"])
        self.grant()
        actual=self.run_scene(NEW)
        expected=self.db.execute("""SELECT COUNT(l.returned_at) FROM loans l JOIN books b
                ON l.book_id=b.book_id AND b.active=0 WHERE l.month=? AND l.status='returned'
                AND l.branch IN ('North','South')""",("2026-01",)).fetchone()[0]
        self.assertEqual((actual["status"],actual["rows"]),("CONFIRMED",[{"value":expected}]))
        self.assertEqual(expected,1)
        self.assertIn('"b"."active" = ?',self.host.audit[-1]["sql"])
        self.assertEqual(self.run_scene(OLD)["rows"],old_total["rows"])
        self.assertEqual(self.run_scene(OLD,req={**self.req,"dimension_term":"类别"})["rows"],old_category["rows"])
        self.assertEqual(old_graph.objects,old_objects)
        self.assertEqual(dict(old_graph.out),old_out)
        self.assertEqual(old_refs,self.reg.graph.requirements("metric.returned_count","dimension.category"))
        for id_,node in old_objects.items():
            self.assertEqual(self.reg.graph.objects[id_],node)
            self.assertEqual(self.reg.graph.out.get(id_,[]),old_out.get(id_,[]))
        self.assertEqual(set(self.reg.graph.objects)-set(old_objects),set(self.spec["objects"]))
        self.assertFalse(any(o["kind"] in ("field","table","guide","tool") for o in self.spec["objects"].values()))
        self.assertEqual(self.run_scene(NEW,"north_reader")["status"],"DENIED")

    def test_incompatible_new_relation_cannot_poison_published_snapshot(self):
        self.publish()
        self.grant()
        self.assertEqual(self.run_scene(NEW)["rows"],[{"value":1}])
        before=self.reg.graph
        altered=copy.deepcopy(self.spec)
        altered["edges"].append({"from":"join.loan_inactive_book","relation":"requires_rule","to":"rule.active_book"})
        self.publish(altered)
        self.assertEqual(self.run_scene(NEW)["rows"],[{"value":1}])
        self.assertIs(self.reg.graph,before)
        self.assertIn("incompatible mandatory predicates",self.reg.last_error)
        self.assertEqual(self.run_scene(OLD)["rows"],[{"value":3}])

    def test_removal_with_shared_knowledge_retained(self):
        self.publish()
        self.grant()
        self.assertEqual(self.run_scene(NEW)["rows"],[{"value":1}])
        (self.directory/"20_inactive_returns.json").unlink()
        self.assertEqual(self.run_scene(NEW)["status"],"NOT_AVAILABLE")
        self.assertEqual(self.run_scene(OLD)["rows"],[{"value":3}])
        self.assertIn("field.books.active",self.reg.graph.objects)

if __name__=="__main__":
    unittest.main()

