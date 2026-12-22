"""Synthetic device reservation, not connected to any external system."""
import sqlite3
from dataclasses import dataclass
from framework import Guide, MainGuide, Node, Step

class DispatchTimeout(Exception):
    pass

@dataclass(frozen=True)
class Rules:
    revision: str
    allowed_actors: frozenset[str]
    allowed_slots: frozenset[str]

class ReservationSubGuide:
    def __init__(self, rules, db, planner=None, fault=None):
        self.rules = rules
        self.db = db
        self.planner = planner or (lambda materials: {"slot": materials["requested_slot"]})
        self.fault = fault
        self.cleaned = 0
        self.db.execute("CREATE TABLE IF NOT EXISTS reservations ("
                        "operation_id TEXT PRIMARY KEY, actor TEXT NOT NULL, slot TEXT UNIQUE NOT NULL)")
        self.db.commit()

    def prepare(self, c):
        r = c["request"]
        if not isinstance(r.get("actor"), str) or not isinstance(r.get("slot"), str):
            return Step("clarify")
        if r["actor"] not in self.rules.allowed_actors:
            return Step("deny")
        if r["slot"] not in self.rules.allowed_slots:
            return Step("deny")
        return Step("ready", {"materials": {"requested_slot": r["slot"],
                                            "revision": self.rules.revision}})

    def propose(self, c):
        # The planner gets scoped materials, not the database or credentials.
        return Step("proposed", {"proposal": self.planner(dict(c["materials"]))})

    def inspect(self, c):
        r, p = c["request"], c["proposal"]
        if (not isinstance(p, dict) or set(p) != {"slot"}
                or p["slot"] != r["slot"]
                or r["actor"] not in self.rules.allowed_actors
                or r["slot"] not in self.rules.allowed_slots
                or c["materials"]["revision"] != self.rules.revision):
            return Step("deny")
        return Step("accepted")

    def execute(self, c):
        r, op = c["request"], c["operation_id"]
        if self.fault == "before_commit":
            raise DispatchTimeout("synthetic timeout before insert")
        try:
            with self.db:
                row = self.db.execute("SELECT actor, slot FROM reservations WHERE operation_id=?",
                                      (op,)).fetchone()
                if row:
                    return Step("written" if row == (r["actor"], r["slot"]) else "conflict")
                self.db.execute("INSERT INTO reservations VALUES (?,?,?)",
                                (op, r["actor"], r["slot"]))
        except sqlite3.IntegrityError:
            return Step("conflict")
        if self.fault == "after_commit":
            raise DispatchTimeout("synthetic lost response after insert")
        return Step("written")

    def check_receipt(self, c):
        row = self.db.execute("SELECT actor, slot FROM reservations WHERE operation_id=?",
                              (c["operation_id"],)).fetchone()
        r = c["request"]
        return Step("confirmed" if row == (r["actor"], r["slot"]) else "unconfirmed")

    def cleanup(self, c):
        # Observable demonstration of a finally hook; no real network resources.
        self.cleaned += 1

    def guide(self):
        return Guide("prepare", {
            "prepare": Node(self.prepare, {"ready": "propose", "clarify": "clarify", "deny": "denied"}),
            "propose": Node(self.propose, {"proposed": "inspect"}),
            "inspect": Node(self.inspect, {"accepted": "execute", "deny": "denied"}),
            "execute": Node(self.execute, {"written": "receipt", "conflict": "conflict",
                                          "timeout": "dispatch_exception"},
                            on_error={DispatchTimeout: "timeout"}, finally_run=self.cleanup),
            "receipt": Node(self.check_receipt, {"confirmed": "confirmed", "unconfirmed": "dispatch_exception"})
        }, {
            "clarify": ("NEEDS_CLARIFICATION", "confirm_request"),
            "denied": ("DENIED", None),
            "conflict": ("CONFLICT", "review_request"),
            "confirmed": ("CONFIRMED", None),
            "dispatch_exception": ("DISPATCH_ABNORMAL", "reconcile_or_handoff"),
        })

    def readback(self, operation_id, actor, slot):
        # Separate, authorized reconciliation: absence is not failure.
        if actor not in self.rules.allowed_actors or slot not in self.rules.allowed_slots:
            return "DENIED"
        row = self.db.execute("SELECT actor, slot FROM reservations WHERE operation_id=?",
                              (operation_id,)).fetchone()
        return "CONFIRMED" if row == (actor, slot) else "UNCONFIRMED"

def demo():
    from dataclasses import asdict
    import json
    rules = Rules("v1", frozenset({"alice"}), frozenset({"09:00", "10:00"}))
    db = sqlite3.connect(":memory:")
    request = {"actor": "alice", "slot": "09:00"}
    for op, fault, req in [
        ("q1", None, request),
        ("q2", None, {"actor": "bob", "slot": "10:00"}),
        ("q3", None, request),
        ("q4", "after_commit", {"actor": "alice", "slot": "10:00"}),
    ]:
        sub = ReservationSubGuide(rules, db, fault=fault)
        print(json.dumps(asdict(MainGuide(sub.guide()).run(op, req))))
        if fault:
            print(json.dumps({"separate_readback": sub.readback(op, req["actor"], req["slot"])}))
    db.close()

if __name__ == "__main__":
    demo()
