"""Isolated, durable item-receipt experiment using the existing handoff ledger.

Actors, current dependency versions, per-item grants and verifier evidence are
trusted adapter inputs; this is not authentication, an SQL verifier or an
execution gateway. No business data or raw results are stored.
"""
from dataclasses import replace
import json
from recovery_ledger import Ledger, Rejected, canonical


class ItemReceiptLedger(Ledger):
    def __init__(self, path, actors, coordinators):
        super().__init__(path, actors, coordinators)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS receipt_plans(
            qid TEXT PRIMARY KEY, source TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS item_receipts(
            qid TEXT NOT NULL, item TEXT NOT NULL, revision INTEGER NOT NULL,
            actor TEXT NOT NULL, status TEXT NOT NULL, dependencies TEXT NOT NULL,
            evidence_ref TEXT NOT NULL, PRIMARY KEY(qid,item,revision));
        """)

    def _owned(self, qid, revision, actor):
        c = self._at(qid, revision)
        if c.owner != actor or actor not in self.actors:
            raise Rejected("not current authorized owner")
        return c

    def register_plan(self, qid, revision, actor, plan):
        """One immutable plan per question. Individual meaning is declared, not inferred."""
        if not plan or any(
            not isinstance(item, str) or not item
            or not isinstance(spec, dict) or set(spec) != {"required", "depends", "source"}
            or type(spec["required"]) is not bool
            or not isinstance(spec["depends"], list) or not spec["depends"]
            or not all(isinstance(d, str) and d for d in spec["depends"])
            or len(set(spec["depends"])) != len(spec["depends"])
            or not isinstance(spec["source"], str) or not spec["source"]
            for item, spec in plan.items()
        ):
            raise Rejected("invalid item plan")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            c = self._owned(qid, revision, actor)
            if c.state != "checking" or self.db.execute(
                "SELECT 1 FROM receipt_plans WHERE qid=?", (qid,)
            ).fetchone():
                raise Rejected("plan already registered or question not checking")
            self.db.execute("INSERT INTO receipt_plans VALUES (?,?)", (qid, canonical(plan)))
            return self._append(replace(c, revision=revision+1), actor, "register_items", {})

    def _plan(self, qid):
        row = self.db.execute("SELECT source FROM receipt_plans WHERE qid=?", (qid,)).fetchone()
        if row is None:
            raise Rejected("no item plan")
        return json.loads(row[0])

    @staticmethod
    def _versions(spec, current):
        return {dep: current[dep] for dep in spec["depends"]
                if isinstance(current.get(dep), str) and current[dep]}

    def record_item(self, qid, revision, actor, item, proof, current, grants):
        """Proof comes from a trusted verifier; neither ownership nor an assertion is proof."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            c = self._owned(qid, revision, actor)
            plan = self._plan(qid)
            if c.state != "checking" or item not in plan or item not in grants:
                raise Rejected("item unavailable")
            spec = plan[item]
            versions = self._versions(spec, current)
            if (len(versions) != len(spec["depends"])
                or proof.get("qid") != qid or proof.get("item") != item
                or proof.get("source") != spec["source"]
                or proof.get("dependencies") != versions
                or proof.get("status") not in {"verified", "conflict", "unknown", "undefined"}
                or not isinstance(proof.get("ref"), str) or not proof["ref"]):
                raise Rejected("invalid or stale proof")
            n = revision+1
            self.db.execute("INSERT INTO item_receipts VALUES (?,?,?,?,?,?,?)",
                            (qid, item, n, actor, proof["status"], canonical(versions), proof["ref"]))
            return self._append(replace(c, revision=n), actor, "record_item", {"item": item})

    def _project(self, c, current, grants):
        plan = self._plan(c.qid)
        visible = {}
        ready = True
        for item, spec in plan.items():
            if item not in grants:
                if spec["required"]:
                    ready = False
                continue
            row = self.db.execute("""SELECT revision,actor,status,dependencies,evidence_ref
                FROM item_receipts WHERE qid=? AND item=? ORDER BY revision DESC LIMIT 1""",
                (c.qid, item)).fetchone()
            if row is None:
                result = {"status": "pending"}
            else:
                rev, author, status, versions, ref = row
                observed = self._versions(spec, current)
                valid = len(observed) == len(spec["depends"]) and observed == json.loads(versions)
                result = {"status": status if valid else "recheck",
                          "recorded_status": status, "revision": rev,
                          "author": author, "evidence_ref": ref}
            visible[item] = result
            if spec["required"] and result["status"] != "verified":
                ready = False
        return {"items": visible, "ready": ready, "state": c.state, "revision": c.revision}

    def project(self, qid, revision, actor, current, grants):
        with self.db:
            self.db.execute("BEGIN")
            return self._project(self._owned(qid, revision, actor), current, grants)

    def finish_items(self, qid, revision, actor, current, grants):
        """Atomic gate against concurrent journal changes; no external write."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            c = self._owned(qid, revision, actor)
            if c.state != "checking" or not self._project(c, current, grants)["ready"]:
                raise Rejected("required items not currently verified")
            return self._append(replace(c, revision=revision+1, state="done"),
                                actor, "finish_items", {})

    def advance(self, qid, revision, actor, action, proof, observed_reference):
        # Keep planned questions on this isolated gate, not the legacy transition path.
        if self.db.execute("SELECT 1 FROM receipt_plans WHERE qid=?", (qid,)).fetchone():
            raise Rejected("planned question uses item receipt gate")
        return super().advance(qid, revision, actor, action, proof, observed_reference)
