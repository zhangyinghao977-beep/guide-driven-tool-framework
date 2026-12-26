"""Isolated durable handoff experiment, not a production coordinator.

The caller's authenticated identity and independently obtained proof are trusted
fixture inputs. The ledger checks ownership, revision, policy and evidence
format, not real identity/receipt authentication. No network or real service.
"""
from dataclasses import dataclass
import hashlib
import json
import sqlite3

class Rejected(ValueError):
    pass

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False)

@dataclass(frozen=True)
class Checkpoint:
    qid:str
    revision:int
    owner:str
    state:str
    reference:str
    policy:str

class Ledger:
    def __init__(self,path,actors,coordinators):
        self.db=sqlite3.connect(path,timeout=5)
        self.actors=frozenset(actors)
        self.coordinators=frozenset(coordinators)
        self.db.executescript("""CREATE TABLE IF NOT EXISTS policies(
            digest TEXT PRIMARY KEY, source TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS events(
            qid TEXT NOT NULL, revision INTEGER NOT NULL, owner TEXT NOT NULL,
            state TEXT NOT NULL, reference TEXT NOT NULL, policy TEXT NOT NULL,
            actor TEXT NOT NULL, action TEXT NOT NULL, proof TEXT NOT NULL,
            PRIMARY KEY(qid,revision));
        """)
    def close(self): self.db.close()
    def _latest(self,qid):
        r=self.db.execute("SELECT qid,revision,owner,state,reference,policy FROM events WHERE qid=? ORDER BY revision DESC LIMIT 1",(qid,)).fetchone()
        if r is None: raise Rejected("unknown question")
        return Checkpoint(*r)
    def read(self,qid): return self._latest(qid)
    def _policy(self,digest):
        raw=self.db.execute("SELECT source FROM policies WHERE digest=?",(digest,)).fetchone()[0]
        assert hashlib.sha256(raw.encode()).hexdigest()==digest
        return json.loads(raw)
    def _append(self,c,actor,action,proof):
        self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?)",
                        (c.qid,c.revision,c.owner,c.state,c.reference,c.policy,actor,action,canonical(proof)))
        return c
    def _create_in_transaction(self,qid,owner,reference,policy):
        if owner not in self.actors: raise Rejected("owner not authorized")
        if policy["initial"] not in policy["states"]: raise Rejected("invalid initial state")
        for actions in policy["states"].values():
            for rule in actions.values():
                if set(rule)!={"evidence","next","same_reference"} or rule["next"] not in policy["states"]:
                    raise Rejected("invalid declaration")
        raw=canonical(policy);digest=hashlib.sha256(raw.encode()).hexdigest()
        self.db.execute("INSERT OR IGNORE INTO policies VALUES (?,?)",(digest,raw))
        return self._append(Checkpoint(qid,0,owner,policy["initial"],reference,digest),owner,"create",{})

    def create(self,qid,owner,reference,policy):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._create_in_transaction(qid,owner,reference,policy)
    def _at(self,qid,revision):
        c=self._latest(qid)
        if c.revision!=revision: raise Rejected("stale checkpoint revision")
        return c
    def choices(self,qid,actor):
        c=self.read(qid)
        if c.owner!=actor or actor not in self.actors: raise Rejected("not current authorized owner")
        return tuple(sorted(self._policy(c.policy)["states"][c.state]))
    def transfer(self,qid,revision,actor,to,incident=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            c=self._at(qid,revision)
            if to not in self.actors: raise Rejected("successor unauthorized")
            if actor==c.owner and actor in self.actors and incident is None:
                action="handoff"
            elif actor in self.coordinators and isinstance(incident,str) and incident.strip():
                action="authorized_takeover"
            else:
                raise Rejected("no approved handoff/takeover")
            return self._append(Checkpoint(qid,revision+1,to,c.state,c.reference,c.policy),
                                actor,action,{"previous_owner":c.owner,"incident":incident})
    def advance(self,qid,revision,actor,action,proof,observed_reference):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            c=self._at(qid,revision)
            if actor!=c.owner or actor not in self.actors: raise Rejected("not current authorized owner")
            rule=self._policy(c.policy)["states"][c.state].get(action)
            if rule is None: raise Rejected("action not registered in current state")
            if proof.get("qid")!=qid or proof.get("kind")!=rule["evidence"] or not proof.get("source"):
                raise Rejected("wrong or missing evidence")
            if rule["same_reference"] and observed_reference!=c.reference:
                raise Rejected("reference changed; recheck required")
            return self._append(Checkpoint(qid,revision+1,actor,rule["next"],c.reference,c.policy),
                                actor,action,proof)
    def history(self,qid):
        return self.db.execute("SELECT revision,owner,state,actor,action,proof FROM events WHERE qid=? ORDER BY revision",(qid,)).fetchall()

class SyntheticService:
    """Independent simulated side-effect DB. Lack of row is NOT proof of non-dispatch."""
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS effects(id INTEGER PRIMARY KEY,qid TEXT NOT NULL)")
        self.db.commit()
    def close(self): self.db.close()
    def send(self,qid):
        with self.db: self.db.execute("INSERT INTO effects(qid) VALUES (?)",(qid,))
    def count(self,qid):
        return self.db.execute("SELECT COUNT(*) FROM effects WHERE qid=?",(qid,)).fetchone()[0]
    def readback(self,qid):
        count=self.count(qid)
        return {"qid":qid,"kind":"authoritative_present" if count==1 else "unknown",
                "source":"synthetic-service-readback","count":count}

