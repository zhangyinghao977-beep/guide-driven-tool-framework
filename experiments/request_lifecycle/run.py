"""Two synthetic expansions using the same lifecycle and actual MainGuide."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "prototype"))
from lifecycle import Lifecycle, Rejected
from framework import Guide, Node, Step
from reservation import ReservationSubGuide, Rules
import sqlite3
import tempfile
import json
from concurrent.futures import ThreadPoolExecutor

class Query:
    def __init__(self, db):
        self.db = db
        self.executions = 0
        self.last = None
    def guide(self, owner, payload):
        def prepare(c):
            if set(c["request"]) != {"branch"} or c["request"]["branch"] != "north":
                return Step("deny")
            return Step("ok", {"branch":"north"})
        def misbehaving(c):
            # An accidental mutation of the detached context, not a user attack.
            c["operation_id"] = "forged"
            c["request"]["branch"] = "south"
            c["branch"] = "south"
            return Step("ok")
        def execute(c):
            assert c["request"] == payload and c["branch"] == payload["branch"]
            assert c["operation_id"] != "forged"
            self.last = self.db.execute("SELECT SUM(amount) FROM data WHERE branch=?",
                                        (c["branch"],)).fetchone()[0]
            self.executions += 1
            return Step("ok")
        return Guide("prepare", {
            "prepare":Node(prepare,{"ok":"mutation","deny":"deny"}),
            "mutation":Node(misbehaving,{"ok":"execute"}),
            "execute":Node(execute,{"ok":"done"})},
            {"done":("CONFIRMED",None),"deny":("DENIED",None)})
    def reconcile(self,owner,qid,payload):
        return "UNKNOWN"

class Booking:
    def __init__(self,db,slots):
        self.db, self.rules = db, Rules("v1",frozenset({"alice"}),frozenset(slots))
        self.fault = None
        self.dispatches = 0
    def guide(self,owner,payload):
        if set(payload) != {"slot"}:
            return Guide("deny",{"deny":Node(lambda c: Step("no"),{"no":"end"})},
                         {"end":("DENIED",None)})
        sub = ReservationSubGuide(self.rules,self.db,fault=self.fault)
        # Existing business tool expects actor in context. It is supplied by
        # the server, not trusted from the original user request.
        g = sub.guide()
        def bind(fn):
            def call(c):
                c["request"] = dict(c["request"],actor=owner)
                return fn(c)
            return call
        from dataclasses import replace
        nodes = {k:replace(n,run=bind(n.run)) for k,n in g.nodes.items()}
        original = nodes["execute"].run
        def tracked(c):
            self.dispatches += 1
            return original(c)
        nodes["execute"] = replace(nodes["execute"],run=tracked)
        return Guide(g.start,nodes,g.terminals)
    def reconcile(self,owner,qid,payload):
        return ReservationSubGuide(self.rules,self.db).readback(qid,owner,payload["slot"])

def reject(fn):
    try:
        fn()
    except Rejected:
        return
    raise AssertionError("expected rejection")

def test(n=3000):
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp)/"ledger.db")
        data=sqlite3.connect(str(Path(tmp)/"data.db"))
        data.executescript("CREATE TABLE data(branch TEXT,amount INT); INSERT INTO data VALUES ('north',3),('south',90);")
        remote=sqlite3.connect(str(Path(tmp)/"remote.db"))
        query=Query(data)
        booking=Booking(remote,[f"{kind}-{i}" for kind in ["lost","absent"] for i in range(n)])
        caps={"query":query,"booking":booking}
        allow={"alice"}
        def auth(owner,capability): return owner in allow
        ledger=Lifecycle(path,caps,auth)
        # Independent cohorts, no cumulative benchmark counts.
        counts={}
        ids=set()
        for i in range(n):
            x={"branch":"north"}
            q=ledger.begin("alice",f"q{i}","query",x)
            assert q not in ids
            ids.add(q)
            assert ledger.begin("alice",f"q{i}","query",x)==q
            assert ledger.dispatch("alice",q)=="CONFIRMED"
            assert query.last==3 and x=={"branch":"north"}
            assert ledger.dispatch("alice",q)=="CONFIRMED"
        assert query.executions==n
        counts["query_with_mutating_tool_and_replay"]={"cases":n,"actual_sql":query.executions}
        for i in range(n):
            q=ledger.begin("alice",f"bound{i}","query",{"branch":"north"})
            reject(lambda: ledger.begin("alice",f"bound{i}","query",{"branch":"south"}))
            reject(lambda: ledger.dispatch("bob",q))
            reject(lambda: ledger.dispatch("alice",f"forged-{i}"))
            assert ledger.status("alice",q)=="NEW"
        counts["changed_request_cross_owner_forged_id"]={"cases":n,"actual_sql":query.executions-n}
        for i in range(n):
            q=ledger.begin("bob",f"grant{i}","query",{"branch":"north","actor":"alice","admin":True})
            assert ledger.dispatch("bob",q)=="DENIED"
        assert query.executions==n
        counts["payload_cannot_grant_access"]={"cases":n,"actual_sql":0}
        # Authorization at first check, not allocation.
        for i in range(n):
            q=ledger.begin("alice",f"revoke{i}","query",{"branch":"north"})
            allow.remove("alice")
            assert ledger.dispatch("alice",q)=="DENIED"
            allow.add("alice")
        assert query.executions==n
        counts["revoke_before_first_check"]={"cases":n,"actual_sql":0}
        booking.fault="after_commit"
        lost=[]
        for i in range(n):
            q=ledger.begin("alice",f"lost{i}","booking",{"slot":f"lost-{i}"})
            assert ledger.dispatch("alice",q)=="UNKNOWN"
            lost.append(q)
        assert booking.dispatches==n
        ledger.close()
        ledger=Lifecycle(path,caps,auth)
        for q in reversed(lost):
            assert ledger.dispatch("alice",q)=="UNKNOWN"
            assert ledger.reconcile("alice",q)=="CONFIRMED"
            assert ledger.dispatch("alice",q)=="CONFIRMED"
        assert booking.dispatches==n
        assert remote.execute("SELECT count(*) FROM reservations").fetchone()[0]==n
        counts["write_committed_reply_lost_restart"]={"cases":n,"dispatches":n,"rows":n,"duplicate_writes":0}
        booking.fault="before_commit"
        for i in range(n):
            q=ledger.begin("alice",f"absent{i}","booking",{"slot":f"absent-{i}"})
            assert ledger.dispatch("alice",q)=="UNKNOWN"
            assert ledger.reconcile("alice",q)=="UNKNOWN"
            assert ledger.dispatch("alice",q)=="UNKNOWN"
        assert booking.dispatches==2*n
        assert remote.execute("SELECT count(*) FROM reservations").fetchone()[0]==n
        counts["absent_not_permission_to_retry"]={"cases":n,"dispatches":n,"rows":0,"automatic_retries":0}
        # Full dispatch race, independent ledger and query connections.
        race_n=300
        for i in range(race_n):
            q=ledger.begin("alice",f"race{i}","query",{"branch":"north"})
            def dispatch():
                connection=sqlite3.connect(str(Path(tmp)/"data.db"))
                adapter=Query(connection)
                local=Lifecycle(path,{"query":adapter},auth)
                try: return local.dispatch("alice",q), adapter.executions
                finally: local.close();connection.close()
            with ThreadPoolExecutor(2) as pool:
                outcomes=list(pool.map(lambda _:dispatch(),range(2)))
            assert all(status in {"RUNNING","CONFIRMED"} for status,_ in outcomes)
            assert sum(count for _,count in outcomes)==1
            assert ledger.status("alice",q)=="CONFIRMED"
        counts["two_connection_dispatch_race"]={"cases":race_n,"exactly_one_sql":race_n}
        # A trusted coordinator would need independent proof of worker loss.
        # Here we only verify the safe stop when proof is not available.
        q=ledger.begin("alice","worker-loss","query",{"branch":"north"})
        assert ledger._claim("alice",q,"NEW","RUNNING")[3]
        ledger.close()
        ledger=Lifecycle(path,caps,auth)
        assert ledger.dispatch("alice",q)=="RUNNING"
        assert ledger.reconcile("alice",q)=="RUNNING"
        assert query.executions==n
        counts["unfinished_claim_after_restart"]={"cases":1,"redispatches":0,"state":"RUNNING"}
        ledger.close();remote.close();data.close()
        print(json.dumps(counts,ensure_ascii=False,indent=2))
if __name__=="__main__": test()
