"""Isolated generic request lifecycle experiment. Not an HTTP/auth server."""
from dataclasses import replace
from copy import deepcopy
import json
import sqlite3
import uuid
from framework import Guide, MainGuide, Step

def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

class Rejected(ValueError):
    pass

def isolated(guide):
    """Trusted adapter boundary: read detached context, write via Step only."""
    def run(fn):
        def wrapped(c):
            step = fn(deepcopy(c))
            if not isinstance(step, Step):
                return step
            return Step(step.outcome, deepcopy(step.updates))
        return wrapped
    def cleanup(fn):
        return lambda c: fn(deepcopy(c))
    return Guide(guide.start, {
        k: replace(n, run=run(n.run), finally_run=cleanup(n.finally_run) if n.finally_run else None)
        for k,n in guide.nodes.items()
    }, guide.terminals)

class Lifecycle:
    """Identity comes from trusted authentication; payload is not credentials.
    SQLite is a local durable ledger. No query result is saved.
    """
    def __init__(self, path, capabilities, authorize):
        self.db = sqlite3.connect(path, timeout=10)
        self.capabilities = capabilities
        self.authorize = authorize
        self.db.execute("""CREATE TABLE IF NOT EXISTS requests(
          qid TEXT PRIMARY KEY, owner TEXT NOT NULL, nonce TEXT NOT NULL,
          capability TEXT NOT NULL, original TEXT NOT NULL, state TEXT NOT NULL,
          UNIQUE(owner,nonce))""")
        self.db.commit()

    def close(self):
        self.db.close()

    def begin(self, owner, nonce, capability, payload):
        if not all(isinstance(x,str) and x for x in (owner,nonce,capability)):
            raise Rejected("missing authenticated identity or correlation")
        if capability not in self.capabilities:
            raise Rejected("unregistered capability")
        raw = canonical(payload)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT qid,capability,original FROM requests WHERE owner=? AND nonce=?",
                (owner,nonce)).fetchone()
            if row:
                if row[1:] != (capability,raw):
                    raise Rejected("begin correlation reused for different request")
                return row[0]
            qid = uuid.uuid4().hex
            self.db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?)",
                            (qid,owner,nonce,capability,raw,"NEW"))
            return qid

    def _read(self, owner,qid):
        row = self.db.execute(
            "SELECT capability,original,state FROM requests WHERE qid=? AND owner=?",
            (qid,owner)).fetchone()
        if row is None:
            raise Rejected("unknown or not owned")
        return row

    def status(self,owner,qid):
        return self._read(owner,qid)[2]

    def _claim(self,owner,qid,expected,claimed):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            capability,raw,state = self._read(owner,qid)
            if state != expected:
                return capability,raw,state,False
            if not self.authorize(owner,capability):
                if expected == "NEW":
                    self.db.execute("UPDATE requests SET state='DENIED' WHERE qid=?", (qid,))
                    return capability, raw, "DENIED", False
                raise Rejected("recovery not authorized")
            self.db.execute("UPDATE requests SET state=? WHERE qid=?", (claimed,qid))
            return capability,raw,claimed,True

    def _finish(self,qid,expected,state):
        with self.db:
            cur = self.db.execute("UPDATE requests SET state=? WHERE qid=? AND state=?",
                                  (state,qid,expected))
            if cur.rowcount != 1:
                raise Rejected("state changed")
        return state

    def dispatch(self,owner,qid):
        capability,raw,state,claimed = self._claim(owner,qid,"NEW","RUNNING")
        if not claimed:
            return state
        # Only the host binds the authenticated owner to the registered adapter.
        # User fields never select or replace the owner or authorization.
        guide = self.capabilities[capability].guide(owner,json.loads(raw))
        receipt = MainGuide(isolated(guide)).run(qid,json.loads(raw))
        # Failed/ambiguous receipts must not become permission to rerun.
        state = {"CONFIRMED":"CONFIRMED","DENIED":"DENIED","CONFLICT":"CONFLICT",
                 "NEEDS_CLARIFICATION":"NEEDS_CLARIFICATION"}.get(receipt.status,"UNKNOWN")
        return self._finish(qid,"RUNNING",state)

    def reconcile(self,owner,qid):
        capability,raw,state,claimed = self._claim(owner,qid,"UNKNOWN","RECONCILING")
        if not claimed:
            return state
        # Business evidence is interpreted by the expansion, not by the core.
        try:
            evidence = self.capabilities[capability].reconcile(owner,qid,json.loads(raw))
        except Exception:
            evidence = "UNKNOWN"
        return self._finish(qid,"RECONCILING","CONFIRMED" if evidence=="CONFIRMED" else "UNKNOWN")
