"""Request admission and lifecycle projection over the existing durable Ledger.

The authenticated requester is not the internal checkpoint owner. No query
results are retained. Trusted service code calls these methods; not an auth API.
"""
import hashlib
import json
import re
import uuid
from recovery_ledger import Ledger, Rejected, canonical

def rule(next_state, evidence):
    return {"next":next_state,"evidence":evidence,"same_reference":True}

POLICY={"initial":"NEW","states":{
    "NEW":{"claim":rule("RUNNING","claimed")},
    "RUNNING":{"finish":rule("FINISHED","receipt"),
               "pause":rule("PAUSED","receipt"),
               "unknown":rule("UNKNOWN","receipt")},
    "UNKNOWN":{"claim_recovery":rule("RECONCILING","claimed")},
    "RECONCILING":{"finish":rule("FINISHED","receipt"),
                   "unknown":rule("UNKNOWN","receipt")},
    "PAUSED":{}, "FINISHED":{}}}
WORKER="host"

class RequestLedger(Ledger):
    def __init__(self,path=":memory:"):
        super().__init__(path,{WORKER},{WORKER})
        self.db.execute("""CREATE TABLE IF NOT EXISTS admitted_requests(
            qid TEXT PRIMARY KEY, requester TEXT NOT NULL, nonce TEXT NOT NULL,
            scene_term TEXT NOT NULL, original TEXT NOT NULL,
            UNIQUE(requester,nonce))""")
        self.db.commit()

    def begin(self, requester, nonce, scene_term, request):
        if not all(isinstance(x,str) and x for x in (requester,nonce,scene_term)):
            raise Rejected("missing identity, correlation or scene")
        if not isinstance(request,dict):
            raise Rejected("request must be an object")
        raw=canonical(request)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT qid,scene_term,original FROM admitted_requests WHERE requester=? AND nonce=?",
                                (requester,nonce)).fetchone()
            if row:
                if row[1:]!=(scene_term,raw):
                    raise Rejected("correlation reused for changed request")
                return row[0]
            qid=uuid.uuid4().hex
            ref=hashlib.sha256(canonical([requester,scene_term,request]).encode()).hexdigest()
            self._create_in_transaction(qid,WORKER,ref,POLICY)
            self.db.execute("INSERT INTO admitted_requests VALUES (?,?,?,?,?)",
                            (qid,requester,nonce,scene_term,raw))
            return qid

    def materials(self, requester,qid):
        row=self.db.execute("SELECT scene_term,original FROM admitted_requests WHERE qid=? AND requester=?",
                            (qid,requester)).fetchone()
        if row is None:
            raise Rejected("unknown or not owned")
        return row[0],json.loads(row[1])

    def receipt(self,requester,qid):
        self.materials(requester,qid)
        c=self.read(qid)
        event=self.db.execute("SELECT proof FROM events WHERE qid=? AND revision=?",
                              (qid,c.revision)).fetchone()
        proof=json.loads(event[0])
        return {"question_id":qid,"status":proof.get("status",c.state),
                "next_action":proof.get("next_action"),"lifecycle":c.state,
                **({"reason":proof["reason"]} if "reason" in proof else {})}

    def _transition(self,c,action,kind,**data):
        return self.advance(c.qid,c.revision,WORKER,action,
                            {"qid":c.qid,"kind":kind,"source":"host",**data},c.reference)

    def claim(self,requester,qid,recovery=False):
        self.materials(requester,qid)
        c=self.read(qid)
        expected,action=("UNKNOWN","claim_recovery") if recovery else ("NEW","claim")
        if c.state!=expected:
            return None
        try:
            return self._transition(c,action,"claimed")
        except Rejected:
            if self.read(qid).revision!=c.revision:
                return None
            raise

    def selected(self,requester,qid):
        self.materials(requester,qid)
        for _,_,_,_,_,raw in reversed(self.history(qid)):
            proof=json.loads(raw)
            if proof.get("selection"):
                return proof["selection"]
        return None

    def finish(self,checkpoint,reply,selection=None):
        # Preserve the business receipt explicitly; never persist result rows.
        status=reply["status"]
        if status in {"DISPATCH_ABNORMAL","GUIDE_EXCEPTION","UNKNOWN","STEP_BUDGET_EXHAUSTED","UNCONFIRMED"}:
            action="unknown"
        elif status=="NEEDS_CLARIFICATION" and checkpoint.state=="RUNNING":
            action="pause"
        else:
            action="finish"
        reason=reply.get("reason")
        # Preserve bounded machine-readable disposition codes, never result
        # rows, source values or unrestricted diagnostic text.
        metadata={"reason":reason} if isinstance(reason,str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}",reason) else {}
        return self._transition(checkpoint,action,"receipt",status=status,
                                next_action=reply.get("next_action"),selection=selection,**metadata)
