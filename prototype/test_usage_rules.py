"""One knowledge/Guide/SQL runtime, with an additive invoice usage expansion."""
import copy
import json
from dataclasses import replace
import os
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unified_host import RuntimeRegistry,Publications,UnifiedHost,Capability
from capability_adapters import query_capability
from knowledge_catalog import load_catalog
from knowledge_graph import Graph,Conflict
from graph_query import Grant,QueryService,client_order,check_access

ROOT=Path(__file__).parent
CAT=ROOT/"invoice_usage_knowledge.json"
N=int(os.environ.get("USAGE_SCOPE_DOMAINS","3"))
STATS="scenario.invoice.stats"
REFUND="scenario.invoice.refund"
from invoice_example import GRANT,create_table,register
REQ=lambda term:{"metric_term":term,"dimension_term":"总计","month":"2026-01"}

class UsageTests(unittest.TestCase):
    def test_same_host_two_reference_frames(self):
        runtime=RuntimeRegistry();db=register(runtime)
        with TemporaryDirectory() as d:
            for f in ("04_invoice_stats.json","05_invoice_refund.json"):
                (Path(d)/f).write_bytes((ROOT/"unified_scenes"/f).read_bytes())
            pubs=Publications(d,ROOT,runtime);host=UnifiedHost(runtime,pubs,{"alice":frozenset({"invoice.query"})})
            try:
                for i,(alias,term,expected) in enumerate([
                    ("示例单据统计","有效金额",100),("示例单据统计","单据笔数",2),
                    ("示例退款核对","退款金额",400)]):
                    q=host.begin("alice",str(i),alias,REQ(term))
                    self.assertEqual(host.execute_request("alice",q)["rows"],[{"value":expected}])
                q=host.begin("alice","cross","示例单据统计",REQ("退款金额"))
                self.assertEqual(host.execute_request("alice",q)["status"],"NEEDS_CLARIFICATION")
                self.assertIs(pubs.active["invoice_stats"][1],pubs.active["invoice_refund"][1])
            finally: host.requests.close();db.close()

    def test_usage_leaves_are_not_global(self):
        raw=load_catalog(CAT);g=Graph(raw)
        for metric,scenario,expected in [
            ("valid_amount",STATS,{"usage.invoice.stats","usage.invoice.valid_amount"}),
            ("document_count",STATS,{"usage.invoice.stats"}),
            ("refund_amount",REFUND,{"usage.invoice.audit","usage.invoice.refund_amount"})]:
            refs=g.requirements("metric.invoice."+metric,"dimension.invoice.total",scenario)
            self.assertEqual(set(refs["usage"]),expected)
        self.assertNotIn("rule.invoice.active",g.requirements("metric.invoice.document_count","dimension.invoice.total",STATS)["predicate"])
        # Same field, wrong frame and missing use are registration failures.
        wrong=copy.deepcopy(raw)
        for edge in wrong["edges"]:
            if edge["from"]=="metric.invoice.valid_amount" and edge["relation"]=="uses_usage":
                edge["to"]="usage.invoice.refund_amount"
        with self.assertRaises(ValueError):
            Graph(wrong).requirements("metric.invoice.valid_amount","dimension.invoice.total",STATS)
        missing=copy.deepcopy(raw)
        missing["edges"]=[e for e in missing["edges"] if not(e["from"]=="metric.invoice.valid_amount" and e["relation"]=="uses_usage")]
        with self.assertRaises(ValueError):
            Graph(missing).requirements("metric.invoice.valid_amount","dimension.invoice.total",STATS)
        wrong_frame=copy.deepcopy(raw);wrong_frame["objects"][STATS]["frame"]="unregistered"
        with self.assertRaises(ValueError):
            Graph(wrong_frame).requirements("metric.invoice.document_count","dimension.invoice.total",STATS)

    def test_relation_registration_is_distinct_from_dependency(self):
        raw=load_catalog(CAT)
        rel={"needs_evidence":("metric","predicate")}
        raw["edges"].append({"from":"metric.invoice.document_count","relation":"needs_evidence","to":"rule.invoice.active"})
        plain=Graph(raw,rel).seal()
        active=Graph(raw,rel,{"needs_evidence"}).seal()
        self.assertNotIn("rule.invoice.active",plain.dependency_closure(["metric.invoice.document_count"]))
        self.assertIn("rule.invoice.active",active.dependency_closure(["metric.invoice.document_count"]))
        with self.assertRaises(ValueError): Graph(raw,rel,{"unknown"})

    def test_declared_dependency_through_registered_host(self):
        raw=load_catalog(CAT)
        raw["edges"].append({"from":"metric.invoice.document_count","relation":"needs_evidence","to":"rule.invoice.active"})
        raw["release"]="usage-contract-control"
        db=sqlite3.connect(":memory:");create_table(db,"invoice")
        with TemporaryDirectory() as d:
            folder=Path(d)
            catalog=folder/"control.json"
            catalog.write_text(json.dumps(raw),encoding="utf-8")
            manifest=json.loads((ROOT/"unified_scenes"/"04_invoice_stats.json").read_text())
            manifest.update(catalog=catalog.name,release=raw["release"])
            scenes=folder/"scenes";scenes.mkdir()
            (scenes/"scene.json").write_text(json.dumps(manifest),encoding="utf-8")
            for declared,expected in [(frozenset(),2),(frozenset({"needs_evidence"}),1)]:
                rt=RuntimeRegistry()
                cap=replace(query_capability(lambda:(db,{"alice":GRANT})),
                            relation_types={"needs_evidence":("metric","predicate")},
                            dependency_relations=declared)
                rt.register("invoice.query",cap)
                host=UnifiedHost(rt,Publications(scenes,folder,rt),{"alice":frozenset({"invoice.query"})})
                try:
                    q=host.begin("alice","q","示例单据统计",REQ("单据笔数"))
                    self.assertEqual(host.execute_request("alice",q)["rows"],[{"value":expected}])
                finally:host.requests.close()
        db.close()

    def test_published_snapshot_does_not_mutate(self):
        g=Graph(load_catalog(CAT)).seal()
        node=g.node("field.invoice.amount");node["physical"]="corrupt"
        g.objects["field.invoice.amount"]["symbols"]=["corrupt"]
        self.assertEqual(g.node("field.invoice.amount")["physical"],"amount")
        self.assertNotIn("symbols",g.node("field.invoice.amount"))
        with self.assertRaises(ValueError):
            g.add_edge("metric.invoice.document_count","requires_join","join.loan_book")

    def test_actual_scope_against_forged_rule(self):
        raw=load_catalog(CAT);db=sqlite3.connect(":memory:");create_table(db,"invoice")
        g=Graph(raw)
        req=REQ("有效金额");order=client_order("Q",req,g,STATS)
        self.assertTrue(check_access(order,g,GRANT))
        wrong=copy.deepcopy(order);wrong["requirements"]["predicate"].remove("rule.invoice.active")
        self.assertFalse(check_access(wrong,g,GRANT))
        service=QueryService(db,g,grants={"alice":GRANT},allowed_scenarios={STATS})
        result=service.query("Q",req,wrong,"alice",STATS)
        self.assertNotEqual(result["status"],"CONFIRMED")
        self.assertIsNone(service.audit[-1]["sql"]);db.close()

    def test_physical_scale(self):
        # Distinct physical coordinates; actual existing QueryService, not a
        # second SQL builder. 3 independent cohorts, same registered declarations.
        raw=load_catalog(CAT)
        db=sqlite3.connect(":memory:")
        rows=[]
        for i in range(N):
            rows.append(create_table(db,f"invoice_{i:04d}",i))
            create_table(db,f"distractor_a_{i:04d}",i+10)
            create_table(db,f"distractor_b_{i:04d}",i+20)
        db.commit();db.execute("PRAGMA query_only=ON")
        actual=[]
        db.set_trace_callback(lambda sql:actual.append(sql) if sql.upper().startswith("SELECT") else None)
        for i,data in enumerate(rows):
            source=copy.deepcopy(raw);source["release"]=f"usage-domain-{i}"
            source["objects"]["table.invoice"]["physical"]=f"invoice_{i:04d}"
            g=Graph(source).seal()
            svc=QueryService(db,g,grants={"alice":GRANT},allowed_scenarios={STATS,REFUND})
            north=[row for row in data if row[4]=="North" and row[5]=="2026-01"]
            for term,scene,expected in [
                ("有效金额",STATS,sum(r[1] for r in north if r[2] and not r[3])),
                ("单据笔数",STATS,sum(1 for r in north if not r[3])),
                ("退款金额",REFUND,sum(r[1] for r in north if r[3]))]:
                req=REQ(term);q=f"{i}-{term}"
                out=svc.query(q,req,client_order(q,req,g,scene),"alice",scene)
                self.assertEqual(out["rows"],[{"value":expected}])
            # A cross-frame request must perform no SQL.
            req=REQ("退款金额");q=f"{i}-wrong"
            self.assertIsNone(client_order(q,req,g,STATS))
            self.assertNotEqual(svc.query(q,req,None,"alice",STATS)["status"],"CONFIRMED")
            self.assertIsNone(svc.audit[-1]["sql"])
        self.assertEqual(len(actual),N*3)
        db.set_trace_callback(None)
        tables=db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        self.assertEqual(tables,N*3)
        print(f"Usage scope: {tables} physical tables, {N*15} rows; each sum/count/refund/cross-frame cohort {N}; actual query SQL {len(actual)}")
        db.close()

if __name__=="__main__": unittest.main()
