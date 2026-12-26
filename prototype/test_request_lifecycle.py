"""Run registered business scenes through the same server-issued request entry."""
import os
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from framework import Guide,MainGuide,Node,Step
from unified_host import RuntimeRegistry,Publications,UnifiedHost
from capability_adapters import DemoAdapters
from request_ledger import RequestLedger,Rejected
from reservation import Rules

ROOT=Path(__file__).parent
QUERY={"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}
N=int(os.environ.get("LIFECYCLE_CASES","3"))
RACE=int(os.environ.get("LIFECYCLE_RACES","3"))

class RequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.scenes=self.path/"scenes";self.scenes.mkdir()
        for name in ("00_query.json","01_routing.json","02_reservation.json"):
            (self.scenes/name).write_bytes((ROOT/"unified_scenes"/name).read_bytes())
        self.runtime=RuntimeRegistry()
        self.adapters=DemoAdapters(self.runtime)
        self.grants={"analyst":frozenset({"library.query","document.routing"}),
                     "alice":frozenset({"device.reservation"})}
        self.ledger=RequestLedger(self.path/"requests.sqlite")
        self.host=UnifiedHost(self.runtime,Publications(self.scenes,ROOT,self.runtime),self.grants,self.ledger)
        self.sql=[]
        self.adapters.query_db.set_trace_callback(lambda s:self.sql.append(s) if s.upper().startswith("SELECT") else None)
        self.adapters.reservation_rules=Rules("v1",frozenset({"alice"}),frozenset(
            f"{prefix}-{i}" for prefix in ("lost","absent","normal") for i in range(N)))
    def tearDown(self):
        self.adapters.close();self.ledger.close();self.tmp.cleanup()
    def query(self,nonce,actor="analyst",request=None):
        return self.host.begin(actor,nonce,"月度借阅查询",QUERY if request is None else request)
    def book(self,i,prefix,fault):
        self.adapters.reservation_fault=fault
        q=self.host.begin("alice",f"{prefix}-{i}","设备预约",{"slot":f"{prefix}-{i}","actor":"untrusted"})
        r=self.host.execute_request("alice",q)
        return q,r
    def test_query_handshake_and_replay(self):
        ids=set()
        for i in range(N):
            q=self.query(str(i));self.assertNotIn(q,ids);ids.add(q)
            self.assertEqual(q,self.query(str(i)))
            self.assertEqual(self.host.execute_request("analyst",q)["rows"],[{"value":3}])
            self.assertEqual(self.host.request_status("analyst",q)["status"],"CONFIRMED")
            self.assertNotIn("rows",self.host.execute_request("analyst",q))
            self.assertEqual([e[4] for e in self.ledger.history(q)],["create","claim","finish"])
            self.assertNotIn("rows",self.ledger.history(q)[-1][-1])
        self.assertEqual(len(self.sql),N)
    def test_changed_request_cross_owner_forged(self):
        for i in range(N):
            q=self.query(str(i))
            with self.assertRaises(Rejected):
                self.query(str(i),request=dict(QUERY,month="2026-02"))
            with self.assertRaises(Rejected):self.host.execute_request("alice",q)
            with self.assertRaises(Rejected):self.host.execute_request("analyst","forged"+str(i))
            self.assertEqual(self.host.request_status("analyst",q)["status"],"NEW")
        self.assertEqual(self.sql,[])
    def test_payload_cannot_grant(self):
        for i in range(N):
            q=self.query(str(i),"intruder",dict(QUERY,actor="analyst",admin=True))
            self.assertEqual(self.host.execute_request("intruder",q)["status"],"NOT_AVAILABLE")
        self.assertEqual(self.sql,[])
    def test_revoke_before_formal_dispatch(self):
        for i in range(N):
            q=self.query(str(i))
            grant=self.grants.pop("analyst")
            try:self.assertEqual(self.host.execute_request("analyst",q)["status"],"NOT_AVAILABLE")
            finally:self.grants["analyst"]=grant
        self.assertEqual(self.sql,[])
    def test_committed_lost_receipt_recover(self):
        qs=[]
        for i in range(N):
            q,r=self.book(i,"lost","after_commit")
            self.assertEqual(r["status"],"DISPATCH_ABNORMAL")
            qs.append(q)
        self.assertEqual(self.adapters.reservation_db.execute("SELECT count(*) FROM reservations").fetchone()[0],N)
        self.ledger.close()
        self.ledger=RequestLedger(self.path/"requests.sqlite")
        self.host.requests=self.ledger
        for q in reversed(qs):
            self.assertEqual(self.host.execute_request("alice",q)["lifecycle"],"UNKNOWN")
            self.assertEqual(self.host.reconcile_request("alice",q)["status"],"CONFIRMED")
            self.assertEqual(self.host.execute_request("alice",q)["status"],"CONFIRMED")
        self.assertEqual(sum("phase" not in row for row in self.host.audit),N)
        self.assertEqual(sum(row.get("phase")=="recovery" for row in self.host.audit),N)
        self.assertTrue(all(row["trace"] in ((("readback","confirmed"),),(("readback","unconfirmed"),))
                            for row in self.host.audit if row.get("phase")=="recovery"))
        self.assertEqual(self.adapters.reservation_db.execute("SELECT count(*) FROM reservations").fetchone()[0],N)
    def test_absent_is_unknown(self):
        for i in range(N):
            q,r=self.book(i,"absent","before_commit")
            self.assertEqual(r["status"],"DISPATCH_ABNORMAL")
            self.assertEqual(self.host.reconcile_request("alice",q)["status"],"UNKNOWN")
            self.assertEqual(self.host.execute_request("alice",q)["lifecycle"],"UNKNOWN")
        self.assertEqual(sum("phase" not in row for row in self.host.audit),N)
        self.assertEqual(sum(row.get("phase")=="recovery" for row in self.host.audit),N)
        self.assertTrue(all(row["trace"] in ((("readback","confirmed"),),(("readback","unconfirmed"),))
                            for row in self.host.audit if row.get("phase")=="recovery"))
        self.assertEqual(self.adapters.reservation_db.execute("SELECT count(*) FROM reservations").fetchone()[0],0)
    def test_recovery_access_rechecked(self):
        q,_=self.book(0,"lost","after_commit")
        self.grants["alice"]=frozenset()
        self.assertEqual(self.host.reconcile_request("alice",q)["status"],"UNKNOWN")
        self.grants["alice"]=frozenset({"device.reservation"})
        self.assertEqual(self.host.reconcile_request("alice",q)["status"],"CONFIRMED")
    def test_two_hosts_one_claim(self):
        for i in range(RACE):
            q=self.query("race"+str(i))
            def dispatch():
                runtime=RuntimeRegistry()
                adapters=DemoAdapters(runtime)
                ledger=RequestLedger(self.path/"requests.sqlite")
                local=UnifiedHost(runtime,Publications(self.scenes,ROOT,runtime),self.grants,ledger)
                try:
                    out=local.execute_request("analyst",q)
                    return len(local.audit),out["status"]
                finally:adapters.close();ledger.close()
            with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:dispatch(),range(2)))
            self.assertEqual(sum(x[0] for x in results),1)
            self.assertEqual(self.host.request_status("analyst",q)["status"],"CONFIRMED")
    def test_unfinished_claim_not_replayed(self):
        q=self.query("lost_worker")
        self.assertIsNotNone(self.ledger.claim("analyst",q))
        self.ledger.close()
        self.ledger=RequestLedger(self.path/"requests.sqlite")
        self.host.requests=self.ledger
        self.assertEqual(self.host.execute_request("analyst",q)["status"],"RUNNING")
        self.assertEqual(self.host.reconcile_request("analyst",q)["status"],"RUNNING")
        self.assertEqual(self.sql,[])
    def test_guide_context_isolation(self):
        original={"payload":{"value":1}}
        seen=[]
        def first(c):
            c["operation_id"]="forged"
            c["request"]["payload"]["value"]=99
            return Step("done",{"output":{"value":3}})
        def second(c):
            seen.append((c["operation_id"],c["request"]["payload"]["value"],c["output"]["value"]))
            c["output"]["value"]=88
            return Step("done")
        def cleanup(c):
            c["request"]["payload"]["value"]=77
        guide=Guide("a",{"a":Node(first,{"done":"b"},finally_run=cleanup),
                         "b":Node(second,{"done":"end"})},{"end":("CONFIRMED",None)})
        self.assertEqual(MainGuide(guide).run("original",original).status,"CONFIRMED")
        self.assertEqual(seen,[("original",1,3)])
        self.assertEqual(original,{"payload":{"value":1}})

if __name__=="__main__":unittest.main()
