"""Independent business oracles for three connected read-only acts."""
import copy,json,os,sqlite3,time,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from expense_recon_example import (PARENT,PARENT_SCENE,ROOT,SOURCE,SCOPE_IDS,catalog,populate,register,request,write_manifests)
from unified_host import RuntimeRegistry,Publications,UnifiedHost
from recovery_ledger import Rejected
import graph_query

N=int(os.environ.get("EXPENSE_DOMAINS","3"))
ACTOR="analyst"
GRANTS={ACTOR:frozenset({PARENT,"expense.query.a.reconcile","expense.query.b.summary"}),
        "a_reader":frozenset({PARENT,"expense.query.a.summary"}),
        "b_reviewer":frozenset({PARENT,"expense.query.b.reconcile"}),
        "no_scope":frozenset({PARENT})}


def build(db,path,domain,overrides=None):
    raw=catalog(domain);path.mkdir(exist_ok=True)
    (path/"catalog.json").write_text(json.dumps(raw,ensure_ascii=False))
    scenes=path/"scenes";write_manifests(scenes,"catalog.json",raw["release"])
    rt=RuntimeRegistry();host=None
    register(rt,db,lambda:host,overrides)
    host=UnifiedHost(rt,Publications(scenes,path,rt),dict(GRANTS))
    return host


def run(host,nonce,payload,actor=ACTOR,alias="多公司发票核对"):
    q=host.begin(actor,nonce,alias,payload)
    return q,host.execute_request(actor,q)


class ExpenseThreeActs(unittest.TestCase):
    def test_physical_scale(self):
        start=time.perf_counter()
        db=sqlite3.connect(":memory:",cached_statements=0);self.addCleanup(db.close)
        rows=sum(populate(db,i) for i in range(N));db.commit()
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0],3*N)
        db.execute("PRAGMA query_only=ON")
        sql=[];db.set_trace_callback(sql.append)
        tally={};sample=None
        with TemporaryDirectory() as directory:
            for i in range(N):
                # A distinct physical coordinate, real publications and actual
                # shared Host, Graph, Guide, Query Tool; not a single giant catalog.
                host=build(db,Path(directory),i)
                try:
                    # Expected values below are independent fixture arithmetic,
                    # not calculated by the tested compiler or graph.
                    cohorts=(
                        ("a_jan",request("A","reconcile",amount=159+2*i),ACTOR,"CONFIRMED",159+2*i,None),
                        ("a_feb",request("A","reconcile","2026-02",98+2*i),ACTOR,"CONFIRMED",98+2*i,None),
                        ("month_changed_only",request("A","reconcile","2026-02",159+2*i),ACTOR,"NEEDS_REVIEW",98+2*i,"TOTAL_MISMATCH"),
                        ("b_summary",request("B","summary",amount=890+2*i),ACTOR,"CONFIRMED",890+2*i,None),
                        ("a_summary",request("A","summary",amount=559+2*i),"a_reader","CONFIRMED",559+2*i,None),
                        ("wrong_tuple",request("B","reconcile"),ACTOR,"DENIED",None,"SCOPE_DENIED"),
                        ("wrong_material",dict(request("A","reconcile"),material=request("B","summary")["material"]),ACTOR,"DENIED",None,"MATERIAL_SCOPE_MISMATCH"),
                        ("bad_ocr",dict(request("A","reconcile"),material={**request("A","reconcile")["material"],"confidence":float("nan")}),ACTOR,"NEEDS_REVIEW",None,"REVIEW_EXTRACTED_MATERIAL"),
                        ("jargon_conflict",{"term":"有效金额"},ACTOR,"NEEDS_CLARIFICATION",None,"SCOPED_JARGON_CONFLICT"),
                        ("unknown_jargon",request("A","reconcile",term="黑话未知"),ACTOR,"NEEDS_CLARIFICATION",None,"UNKNOWN_SCOPED_TERM"),
                        ("amount_mismatch",request("A","reconcile",amount=999999),ACTOR,"NEEDS_REVIEW",159+2*i,"TOTAL_MISMATCH"),
                    )
                    for name,payload,actor,status,total,reason in cohorts:
                        before=len(sql);audit_before=len(host.audit)
                        q,out=run(host,name,payload,actor)
                        self.assertEqual(out["question_id"],q,(name,i))
                        self.assertEqual(out["status"],status,(name,i,out))
                        self.assertEqual(out.get("reason"),reason,(name,i,out))
                        self.assertEqual(out.get("observed_total"),total,(name,i,out))
                        audit=host.audit[audit_before:]
                        self.assertTrue(all(event["question_id"]==q for event in audit))
                        self.assertEqual(len(sql)-before,int(total is not None),(name,i))
                        if total is not None:
                            self.assertEqual(len(audit),2)
                            self.assertEqual(audit[0]["domain"]["question_id"],q)
                            self.assertEqual(audit[1]["domain"]["child_question_id"],q)
                            statement=sql[-1]
                            self.assertIn(f'"expense_invoice_{i:04d}"',statement)
                            self.assertIn(f"'{payload['material']['month']}'",statement)
                            self.assertIn(f"'{payload['scope']['company']}'",statement)
                            if payload["scope"]["action"]=="reconcile":
                                self.assertEqual(statement.count("EXISTS ("),2)
                        else:
                            self.assertEqual(len(audit),1)
                            self.assertNotIn("child_question_id",audit[0]["domain"])
                        if status=="NEEDS_CLARIFICATION":
                            self.assertEqual(host.request_status(actor,q)["lifecycle"],"PAUSED")
                            before_replay=len(sql)
                            replay=host.execute_request(actor,q)
                            self.assertEqual(replay["reason"],reason)
                            self.assertNotIn("observed_total",replay)
                            self.assertEqual(len(sql),before_replay)
                        tally[name]=tally.get(name,0)+1
                        if i==0 and name=="a_jan":
                            sample={"query":sql[-1],"parent_trace":audit[1]["trace"],"child_trace":audit[0]["trace"],"result":total}
                    # Child address is not a publicly callable scene, even for
                    # an actor allowed to invoke it through the parent.
                    before=len(sql)
                    _,out=run(host,"try_direct",{"metric_term":"有附件及审核的过账金额","dimension_term":"总计","month":"2026-01"},alias="expense_a_reconcile")
                    self.assertEqual(out["status"],"NOT_AVAILABLE")
                    self.assertEqual(len(sql),before)
                    tally["direct_child_denied"]=tally.get("direct_child_denied",0)+1
                finally:
                    host.requests.close()
        db.set_trace_callback(None)
        self.assertEqual(set(tally.values()),{N})
        self.assertEqual(len(sql),6*N)
        print(json.dumps({"physical_tables":3*N,"rows":rows,"independent_cohorts":tally,
                          "business_selects":len(sql),"seconds":round(time.perf_counter()-start,3),"sample":sample},ensure_ascii=False))

    def test_independent_grant_revocation_and_immutable_original(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        statements=[];db.set_trace_callback(statements.append)
        with TemporaryDirectory() as d:
            host=build(db,Path(d),0);self.addCleanup(host.requests.close)
            r=request("A","reconcile")
            q=host.begin(ACTOR,"qid", "多公司发票核对",r)
            r["material"]["month"]="2026-02"
            self.assertEqual(host.requests.materials(ACTOR,q)[1]["material"]["month"],"2026-01")
            with self.assertRaises(Rejected):host.begin(ACTOR,"qid","多公司发票核对",r)
            with self.assertRaises(Rejected):host.execute_request("a_reader",q)
            # Before formal QueryService permission check, revoke selected scope.
            original=graph_query.inspect
            def revoke_on_inspect(*args,**kwargs):
                value=original(*args,**kwargs)
                host.capability_grants[ACTOR]-={"expense.query.a.reconcile"}
                return value
            with patch.object(graph_query,"inspect",side_effect=revoke_on_inspect):
                out=host.execute_request(ACTOR,q)
            self.assertNotIn("observed_total",out)
            self.assertEqual(out["status"],"DENIED")
            self.assertEqual(statements,[])
            self.assertEqual(run(host,"summary-still-granted",request("B","summary",amount=890))[1]["observed_total"],890)
            # Restore, then revoke after formal check in the plan compiler.
            host.capability_grants[ACTOR]|={"expense.query.a.reconcile"}
            compile_original=graph_query.compiler
            def after_check(*args,**kwargs):
                host.capability_grants[ACTOR]-={"expense.query.a.reconcile"}
                return compile_original(*args,**kwargs)
            with patch.object(graph_query,"compiler",side_effect=after_check):
                self.assertEqual(run(host,"formal",request("A","reconcile"))[1]["observed_total"],159)
            self.assertEqual(run(host,"next",request("A","reconcile"))[1]["status"],"DENIED")
            self.assertEqual(len(statements),2)

    def test_scope_view_and_receipt(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        with TemporaryDirectory() as d:
            host=build(db,Path(d),0);self.addCleanup(host.requests.close)
            _,res=run(host,"visible",{"term":"有效金额"},"a_reader")
            self.assertEqual(res["visible_scopes"],[{"company":"A","action":"summary"}])
            self.assertNotIn("definition",res)
            _,res=run(host,"none",{"term":"有效金额"},"no_scope")
            self.assertEqual(res["visible_scopes"],[])
            self.assertEqual(res["status"],"DENIED")
            trace=[];db.set_trace_callback(trace.append)
            self.assertEqual(run(host,"tuple-a-summary",request("A","summary",amount=559))[1]["status"],"DENIED")
            self.assertEqual(run(host,"tuple-b-reconcile",request("B","reconcile",amount=90))[1]["status"],"DENIED")
            self.assertEqual(trace,[])
            q,out=run(host,"first",request("A","reconcile"))
            self.assertEqual(out["observed_total"],159)
            trace=[];db.set_trace_callback(trace.append)
            replay=host.execute_request(ACTOR,q)
            self.assertEqual(replay["lifecycle"],"FINISHED")
            self.assertNotIn("observed_total",replay)
            self.assertEqual(trace,[])
            # The persisted request receipt stores disposition, not result data.
            proof=json.loads(host.requests.history(q)[-1][-1])
            self.assertNotIn("observed_total",proof)
            self.assertNotIn("rows",proof)

    def test_publication_internal_child_cannot_be_exposed(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        with TemporaryDirectory() as d:
            p=Path(d);host=build(db,p,0);self.addCleanup(host.requests.close)
            old=host.publications.fingerprint
            path=p/"scenes"/"expense_a_reconcile.json"
            m=json.loads(path.read_text());m["visibility"]="public";path.write_text(json.dumps(m))
            self.assertFalse(host.publications.refresh())
            self.assertEqual(host.publications.fingerprint,old)
            self.assertEqual(run(host,"old-valid",request("A","reconcile"))[1]["observed_total"],159)

    def test_denied_field_and_independent_actual_sql_verifier(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        statements=[];db.set_trace_callback(statements.append)
        with TemporaryDirectory() as d:
            overrides={(ACTOR,"expense.query.a.reconcile"):{"field.expense.approval.state"}}
            host=build(db,Path(d),0,overrides);self.addCleanup(host.requests.close)
            self.assertEqual(run(host,"field",request("A","reconcile"))[1]["status"],"DENIED")
            self.assertEqual(statements,[])
            overrides.clear()
            compiler=graph_query.compiler
            def wrong_company(*args,**kwargs):
                sql,params=compiler(*args,**kwargs)
                return sql,["B" if p=="A" else p for p in params]
            with patch.object(graph_query,"compiler",side_effect=wrong_company):
                self.assertEqual(run(host,"forged",request("A","reconcile"))[1]["status"],"DENIED")
            self.assertEqual(statements,[])
            self.assertEqual(host.audit[-2]["domain"]["verification_error"],"SQL_SCOPE_MISMATCH")

    def test_independent_fanout_control(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit()
        # Intentionally wrong aggregation: rows multiply by three attachments.
        wrong=db.execute("""SELECT SUM(i.amount) FROM expense_invoice_0000 i
            JOIN expense_attachment_0000 a ON i.invoice_id=a.invoice_id
            JOIN expense_approval_0000 p ON i.invoice_id=p.invoice_id
            WHERE i.company='A' AND i.month='2026-01' AND i.status='paid'
            AND a.tag='receipt' AND p.state='accepted'""").fetchone()[0]
        self.assertEqual(wrong,477)
        db.execute("PRAGMA query_only=ON")
        with TemporaryDirectory() as d:
            host=build(db,Path(d),0);self.addCleanup(host.requests.close)
            self.assertEqual(run(host,"safe",request("A","reconcile"))[1]["observed_total"],159)

    def test_same_running_host_adds_expense_without_replacing_library(self):
        from capability_adapters import DemoAdapters
        from unified_host import AdditiveSource
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        with TemporaryDirectory() as d:
            p=Path(d);rt=RuntimeRegistry();adapters=DemoAdapters(rt);self.addCleanup(adapters.close)
            (p/"00_query.json").write_bytes((ROOT/"unified_scenes"/"00_query.json").read_bytes())
            host=UnifiedHost(rt,Publications(p,ROOT,rt,additive_sources={
                "library.query.read":AdditiveSource("query_graph_v3.json","library.query")}),
                {**GRANTS,ACTOR:GRANTS[ACTOR]|{"library.query"}})
            self.addCleanup(host.requests.close)
            library={"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}
            first=run(host,"before",library,alias="月度借阅查询")[1]
            self.assertEqual(first["rows"],[{"value":3}])
            self.assertEqual(run(host,"unavailable",request("A","reconcile"))[1]["status"],"NOT_AVAILABLE")
            register(rt,db,lambda:host)
            write_manifests(p,"expense_recon_knowledge.json",SOURCE["release"])
            self.assertEqual(run(host,"new",request("A","reconcile"))[1]["observed_total"],159)
            self.assertEqual(run(host,"after",library,alias="月度借阅查询")[1]["rows"],first["rows"])

    def test_child_catalog_must_match_parent_coordinate(self):
        db=sqlite3.connect(":memory:");self.addCleanup(db.close)
        populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
        with TemporaryDirectory() as d:
            p=Path(d);host=build(db,p,0);self.addCleanup(host.requests.close)
            # Same release label but different catalog address cannot be
            # silently used as a child of the chosen parent snapshot.
            (p/"different.json").write_bytes((p/"catalog.json").read_bytes())
            path=p/"scenes"/"expense_a_reconcile.json"
            m=json.loads(path.read_text());m["catalog"]="different.json";path.write_text(json.dumps(m))
            self.assertTrue(host.publications.refresh())
            trace=[];db.set_trace_callback(trace.append)
            _,out=run(host,"coordinate",request("A","reconcile"))
            self.assertEqual(out["reason"],"STALE_OR_MISSING_SCOPE")
            self.assertEqual(trace,[])
