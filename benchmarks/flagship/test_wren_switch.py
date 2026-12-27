"""Optional integrated Wren execution DLC checks. Run explicitly, not core CI.

Requires wrenai/wren-core-py, SQLGlot and DuckDB; core is unchanged and stdlib.
"""
import json,os,resource,sys,time,unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"prototype"))
sys.path.insert(0,str(Path(__file__).resolve().parent/"comparison"))
from wren_execution import wren_query_capability,transform,verify_transformed_sql,WrenArtifactRejected
from compare_query import load_fixture,canonical_mdl
from expense_recon_example import PARENT,SOURCE,catalog,register,request,write_manifests
from test_expense_recon import GRANTS,ACTOR,run
from graph_query import Graph,Grant,client_order,plan_for,compiler
from expense_recon_example import RELATION_TYPES
from unified_host import RuntimeRegistry,Publications,UnifiedHost
import duckdb

N=int(os.environ.get("WREN_SWITCH_DOMAINS","12"))
ARM=os.environ.get("WREN_SWITCH_ARM","wren")


class CountingConnection:
    def __init__(self,raw):
        self.raw=raw
        self.executed=[]
    def execute(self,sql,params):
        self.executed.append((sql,tuple(params)))
        return self.raw.execute(sql,params)


def build(db,path,domain,arm,planner=transform):
    raw=catalog(domain);path.mkdir(exist_ok=True)
    (path/"catalog.json").write_text(json.dumps(raw,ensure_ascii=False))
    scenes=path/"scenes";write_manifests(scenes,"catalog.json",raw["release"])
    runtime=RuntimeRegistry();host=None
    if arm=="native":
        register(runtime,db,lambda:host)
    else:
        register(runtime,db,lambda:host,query_factory=lambda deps:wren_query_capability(deps,planner))
    host=UnifiedHost(runtime,Publications(scenes,path,runtime),dict(GRANTS))
    return host


class SwitchTests(unittest.TestCase):
    def test_physical_scale(self):
        start=time.perf_counter();raw=duckdb.connect(":memory:",config={"threads":1});self.addCleanup(raw.close)
        rows=load_fixture(raw,N);db=CountingConnection(raw);prepared=time.perf_counter()
        counts=Counter();observed=0;request_time=0.;sample=None
        with TemporaryDirectory() as d:
            for i in range(N):
                host=build(db,Path(d),i,ARM)
                try:
                    # One request per coordinate; rotate 12 known cohorts, no
                    # cumulative counts with prior full flagship or OSS studies.
                    cohorts=(
                        ("a_jan",request("A","reconcile",amount=159+2*i),ACTOR,"CONFIRMED",159+2*i,None),
                        ("a_feb",request("A","reconcile","2026-02",98+2*i),ACTOR,"CONFIRMED",98+2*i,None),
                        ("month_changed_only",request("A","reconcile","2026-02",159+2*i),ACTOR,"NEEDS_REVIEW",98+2*i,"TOTAL_MISMATCH"),
                        ("b_summary",request("B","summary",amount=890+2*i),ACTOR,"CONFIRMED",890+2*i,None),
                        ("a_summary",request("A","summary",amount=559+2*i),"a_reader","CONFIRMED",559+2*i,None),
                        ("wrong_tuple",request("B","reconcile"),ACTOR,"DENIED",None,"SCOPE_DENIED"),
                        ("wrong_material",dict(request("A","reconcile"),material=request("B","summary")["material"]),ACTOR,"DENIED",None,"MATERIAL_SCOPE_MISMATCH"),
                        ("invalid_confidence",dict(request("A","reconcile"),material={**request("A","reconcile")["material"],"confidence":float("nan")}),ACTOR,"NEEDS_REVIEW",None,"REVIEW_EXTRACTED_MATERIAL"),
                        ("jargon_conflict",{"term":"有效金额"},ACTOR,"NEEDS_CLARIFICATION",None,"SCOPED_JARGON_CONFLICT"),
                        ("unknown_jargon",request("A","reconcile",term="黑话未知"),ACTOR,"NEEDS_CLARIFICATION",None,"UNKNOWN_SCOPED_TERM"),
                        ("amount_mismatch",request("A","reconcile",amount=999999),ACTOR,"NEEDS_REVIEW",159+2*i,"TOTAL_MISMATCH"),
                        ("direct_child_denied",{"metric_term":"有附件及审核的过账金额","dimension_term":"总计","month":"2026-01"},ACTOR,"NOT_AVAILABLE",None,None),
                    )
                    name,payload,actor,status,total,reason=cohorts[i%len(cohorts)]
                    alias="expense_a_reconcile" if name=="direct_child_denied" else "多公司发票核对"
                    before=len(db.executed);t=time.perf_counter()
                    q,out=run(host,name,payload,actor,alias);request_time+=time.perf_counter()-t
                    self.assertEqual(out["question_id"],q,(name,i,out))
                    self.assertEqual((out["status"],out.get("observed_total"),out.get("reason")),(status,total,reason),(name,i,out))
                    self.assertTrue(all(a["question_id"]==q for a in host.audit))
                    self.assertEqual(len(db.executed)-before,int(total is not None))
                    if total is not None:
                        observed+=1
                        self.assertEqual(len(host.audit),2)
                        child,parent=host.audit
                        self.assertEqual(parent["domain"]["child_question_id"],q)
                        actual_sql,params=db.executed[-1]
                        self.assertIn(payload["scope"]["company"],params)
                        self.assertIn(payload["material"]["month"],params)
                        if ARM=="wren":
                            proof=child["domain"]["execution_artifacts"]
                            self.assertEqual(len(proof),1)
                            self.assertTrue(proof[0]["verified"] and proof[0]["database_called"])
                            self.assertEqual(proof[0]["actual_sql"],actual_sql)
                            self.assertEqual(proof[0]["approved_sql"],child["domain"]["sql"])
                            self.assertGreater(proof[0]["transparent_layers"],0)
                        if sample is None:
                            sample={"outcome":total,"parent_trace":parent["trace"],"child_trace":child["trace"],
                                    "actual_sql":actual_sql,"bound_parameters":params}
                    else:
                        self.assertEqual(len(host.audit),1)
                        self.assertNotIn("child_question_id",host.audit[0].get("domain",{}))
                    if status=="NEEDS_CLARIFICATION":
                        self.assertEqual(host.request_status(actor,q)["lifecycle"],"PAUSED")
                    counts[name]+=1
                finally:
                    host.requests.close()
        self.assertEqual(len(db.executed),observed)
        print(json.dumps({"arm":ARM,"physical_tables":3*N,"rows":rows,"independent_requests":N,
                          "correct":sum(counts.values()),"cohorts":counts,"business_selects":observed,
                          "db_setup_s":round(prepared-start,4),"request_execution_s":round(request_time,4),
                          "whole_test_s":round(time.perf_counter()-start,4),
                          "peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),
                          "sample":sample},ensure_ascii=False))

    def test_actual_transformed_artifact_negative_controls(self):
        raw=duckdb.connect(":memory:",config={"threads":1});self.addCleanup(raw.close)
        load_fixture(raw,1);db=CountingConnection(raw)
        changes={
            "change_inner_scope":lambda sql:sql.replace('"i"."company" IN (?)','"i"."status" IN (?)'),
            "wrong_projection":lambda sql:sql.replace('SELECT authorized_read."value"','SELECT 1 AS value',1),
            "outer_filter":lambda sql:sql+" WHERE 1=0",
            "outer_limit":lambda sql:sql+" LIMIT 1",
            "outer_distinct":lambda sql:sql.replace("SELECT ","SELECT DISTINCT ",1),
            "extra_statement":lambda sql:sql+"; SELECT 1",
            "remove_wrapper":lambda sql:None,
        }
        with TemporaryDirectory() as d:
            for name,change in changes.items():
                def planner(approved,change=change):
                    actual=transform(approved)
                    return approved if change(actual) is None else change(actual)
                host=build(db,Path(d),0,"wren",planner)
                try:
                    q,out=run(host,name,request("A","reconcile"))
                    self.assertNotEqual(out["status"],"CONFIRMED")
                    self.assertEqual(db.executed,[])
                    child=host.audit[-2]
                    self.assertEqual(child["domain"]["execution_artifacts"][0]["reason"],"WREN_ARTIFACT_REJECTED")
                    self.assertFalse(child["domain"]["execution_artifacts"][0]["database_called"])
                finally:host.requests.close()
        # The ordinary strong precheck remains independent of Wren: a forged
        # canonical SQL never reaches the optional planner.
        from unittest.mock import patch
        import graph_query
        n=[]
        def should_not_plan(sql):n.append(sql);return transform(sql)
        original=graph_query.compiler
        def change_bound_company(*args,**kwargs):
            sql,params=original(*args,**kwargs)
            return sql,["B" if x=="A" else x for x in params]
        with TemporaryDirectory() as d,patch.object(graph_query,"compiler",side_effect=change_bound_company):
            host=build(db,Path(d),0,"wren",should_not_plan)
            try:
                _,out=run(host,"precheck",request("A","reconcile"))
                self.assertEqual(out["status"],"DENIED")
                self.assertEqual(n,[])
                self.assertEqual(db.executed,[])
            finally:host.requests.close()

    def test_native_semantic_plan_does_not_fit_closed_execution_proof(self):
        from wren_smoke import mdl,ctx
        # Wren's native semantic model legitimately expands to an aggregation
        # tree; the existing independent SQL scope verifier does not establish
        # equivalence for that syntax. Don't execute it through this adapter.
        graph=Graph(catalog(0),relation_types=RELATION_TYPES).seal()
        fields=frozenset(k for k in graph.objects if k.startswith("field.expense."))
        req={"metric_term":"有附件及审核的过账金额","dimension_term":"总计","month":"2026-01"}
        order=client_order("q",req,graph,"scenario.expense.reconcile")
        grant=Grant(fields,("A",),frozenset({"metric.expense.verified"}),frozenset({"dimension.expense.total"}),frozenset())
        approved,params=compiler(plan_for(order),graph,grant)
        native=ctx(canonical_mdl(mdl(protected=True)),frozenset({("company","'A'")})).transform_sql("SELECT SUM(amount) FROM verified_invoices WHERE month='2026-01'")
        with self.assertRaises(WrenArtifactRejected):
            verify_transformed_sql(approved,native,params)

if __name__=="__main__":unittest.main()
