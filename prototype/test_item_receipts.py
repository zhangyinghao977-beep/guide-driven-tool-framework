import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from item_receipts import ItemReceiptLedger, Rejected

PLAN = json.loads((Path(__file__).parent / "fixtures/item_receipt_plan.json").read_text())
POLICY = {"initial": "checking", "states": {"checking": {}, "done": {}}}
CURRENT = {dep: "v1" for spec in PLAN.values() for dep in spec["depends"]}
ALL = set(PLAN)
FIRST = list(PLAN)[:8]


class ItemReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name)/"journal.db"
        self.a = ItemReceiptLedger(self.path, {"A","B"}, {"C"})
        c = self.a.create("Q", "A", "release1", POLICY)
        self.c = self.a.register_plan("Q", c.revision, "A", PLAN)
        self.b = ItemReceiptLedger(self.path, {"A","B"}, {"C"})
    def tearDown(self):
        self.a.close()
        self.b.close()
        self.tmp.cleanup()
    def proof(self, item, status="verified", current=CURRENT, qid="Q", plan=PLAN):
        spec = plan[item]
        return {"qid": qid, "item": item, "source": spec["source"],
                "dependencies": {d: current[d] for d in spec["depends"]},
                "status": status, "ref": "test-"+item}
    def record(self, ledger, actor, item, status="verified", current=CURRENT, grants=ALL):
        c = ledger.read("Q")
        return ledger.record_item("Q", c.revision, actor, item,
                                  self.proof(item,status,current), current, grants)
    def first_eight(self):
        for item in FIRST:
            self.c = self.record(self.a,"A",item)
    def handoff(self):
        self.c = self.a.transfer("Q",self.c.revision,"A","B")
        return self.c
    def projection(self, current=CURRENT, grants=ALL):
        return self.b.project("Q",self.b.read("Q").revision,"B",current,grants)

    def test_successor_inherits_eight_without_rechecking(self):
        self.first_eight()
        self.handoff()
        view = self.projection()
        self.assertEqual(sum(v["status"]=="verified" for v in view["items"].values()),8)
        self.assertTrue(all(view["items"][i]["author"]=="A" for i in FIRST))
        self.assertFalse(view["ready"])
        with self.assertRaises(Rejected):
            self.b.finish_items("Q",self.c.revision,"B",CURRENT,ALL)
        self.c=self.record(self.b,"B","amount")
        self.c=self.record(self.b,"B","note","undefined")
        self.assertTrue(self.projection()["ready"])
        self.c=self.b.finish_items("Q",self.c.revision,"B",CURRENT,ALL)
        self.assertEqual(self.c.state,"done")
        self.assertEqual(self.b.db.execute("SELECT count(*) FROM item_receipts").fetchone()[0],10)

    def test_dependency_change_only_invalidates_related_items(self):
        self.first_eight()
        self.handoff()
        changed={**CURRENT,"unit_rule":"v2"}
        view=self.projection(changed)
        self.assertEqual({i for i,v in view["items"].items() if v["status"]=="recheck"},
                         {"unit","quantity"})
        self.assertEqual(sum(v["status"]=="verified" for v in view["items"].values()),6)
        self.assertEqual(view["items"]["unit"]["recorded_status"],"verified")
        self.c=self.record(self.b,"B","unit",current=changed)
        self.assertEqual(self.projection(changed)["items"]["unit"]["author"],"B")
        self.assertEqual(self.b.db.execute("SELECT count(*) FROM item_receipts WHERE item='unit'").fetchone()[0],2)

    def test_missing_dependency_cannot_certify(self):
        self.first_eight()
        self.handoff()
        missing={k:v for k,v in CURRENT.items() if k!="source"}
        self.assertTrue(all(self.projection(missing)["items"][i]["status"]=="recheck" for i in FIRST))

    def test_revoked_item_does_not_leak_receipt_or_authorize_finish(self):
        self.first_eight()
        self.handoff()
        self.c=self.record(self.b,"B","amount")
        allowed=ALL-{"location"}
        view=self.projection(grants=allowed)
        self.assertNotIn("location",view["items"])
        self.assertFalse(view["ready"])
        with self.assertRaises(Rejected):
            self.b.finish_items("Q",self.c.revision,"B",CURRENT,allowed)

    def test_stale_owner_and_old_revision_rejected(self):
        self.first_eight()
        old=self.c
        self.handoff()
        for rev,actor in [(old.revision,"A"),(self.c.revision,"A"),(old.revision,"B")]:
            with self.assertRaises(Rejected):
                self.a.record_item("Q",rev,actor,"amount",self.proof("amount"),CURRENT,ALL)

    def test_wrong_question_item_source_and_version_rejected(self):
        self.first_eight()
        self.handoff()
        good=self.proof("amount")
        for p in [{**good,"qid":"OTHER"},{**good,"item":"note"},
                  {**good,"source":"unregistered-source"},
                  {**good,"dependencies":{"source":"old","amount_rule":"v1"}}]:
            with self.assertRaises(Rejected):
                self.b.record_item("Q",self.c.revision,"B","amount",p,CURRENT,ALL)
        self.assertEqual(self.b.read("Q"),self.c)

    def test_unknown_conflict_and_undefined_distinct(self):
        self.handoff()
        for status in ("unknown","conflict","undefined"):
            self.c=self.record(self.b,"B","amount",status)
            self.assertEqual(self.projection()["items"]["amount"]["status"],status)
            self.assertFalse(self.projection()["ready"])
        self.assertEqual(self.b.db.execute("SELECT count(*) FROM item_receipts").fetchone()[0],3)

    def test_plan_is_immutable_and_optional_is_configurable(self):
        alt=copy.deepcopy(PLAN)
        alt["note"]["required"]=True
        with self.assertRaises(Rejected):
            self.a.register_plan("Q",self.c.revision,"A",alt)
        c=self.a.create("Q2","A","release2",POLICY)
        c=self.a.register_plan("Q2",c.revision,"A",alt)
        for item in alt:
            if item!="note":
                c=self.a.record_item("Q2",c.revision,"A",item,
                   self.proof(item,qid="Q2",plan=alt),CURRENT,ALL)
        self.assertFalse(self.a.project("Q2",c.revision,"A",CURRENT,ALL)["ready"])
        self.assertEqual(self.a.read("Q"),self.c)

    def test_independent_fixture_checks_and_local_rework(self):
        # A fictional packing slip and independently registered rules; the
        # check functions are adapter fixtures, not reasoning-model output.
        from collections import Counter
        fixture = {"id":"P7", "sku":"CUBE", "boxes":2, "items":14,
                   "box_size":7, "vendor_ref":"R4", "rack":"J3",
                   "currency":"XCU", "time":"2040-01-01", "price":3, "total":42}
        calls=Counter()
        unit_rule={"size":7}
        checks={
            "document_identity":lambda:fixture["id"]=="P7",
            "category":lambda:fixture["sku"] in {"CUBE"},
            "unit":lambda:fixture["box_size"]==unit_rule["size"],
            "quantity":lambda:fixture["boxes"]*unit_rule["size"]==fixture["items"],
            "reference":lambda:fixture["vendor_ref"]=="R4",
            "location":lambda:fixture["rack"] in {"J3","J4"},
            "currency":lambda:fixture["currency"]=="XCU",
            "timestamp":lambda:fixture["time"]=="2040-01-01",
            "amount":lambda:fixture["price"]*fixture["items"]==fixture["total"],
            "note":lambda:None,
        }
        def verify(ledger,actor,item,current):
            calls[actor,item]+=1
            result=checks[item]()
            status="undefined" if result is None else "verified" if result else "conflict"
            return self.record(ledger,actor,item,status,current)
        for item in FIRST:
            self.c=verify(self.a,"A",item,CURRENT)
        self.handoff()
        for item,v in self.projection()["items"].items():
            if v["status"]=="pending":
                self.c=verify(self.b,"B",item,CURRENT)
        self.assertEqual(sum(calls.values()),10)
        self.assertEqual(sum(n for (actor,_),n in calls.items() if actor=="B"),2)
        # Change only the independent unit rule; no blanket rework.
        unit_rule["size"]=8
        changed={**CURRENT,"unit_rule":"v2"}
        self.assertEqual({item for item,v in self.projection(changed)["items"].items()
                          if v["status"]=="recheck"},{"unit","quantity"})
        for item,v in self.projection(changed)["items"].items():
            if v["status"]=="recheck":
                self.c=verify(self.b,"B",item,changed)
        self.assertEqual(sum(calls.values()),12)
        self.assertEqual({item for item,v in self.projection(changed)["items"].items()
                          if v["status"]=="conflict"},{"unit","quantity"})
        with self.assertRaises(Rejected):
            self.b.finish_items("Q",self.c.revision,"B",changed,ALL)
        # A subsequent registered rule revision restores the original size.
        unit_rule["size"]=7
        changed={**CURRENT,"unit_rule":"v3"}
        for item,v in self.projection(changed)["items"].items():
            if v["status"]=="recheck":
                self.c=verify(self.b,"B",item,changed)
        self.assertEqual(sum(calls.values()),14)
        self.c=self.b.finish_items("Q",self.c.revision,"B",changed,ALL)
        self.assertEqual(self.c.state,"done")
        with self.assertRaises(Rejected):
            verify(self.b,"B","quantity",changed)

    def test_exceptional_takeover_and_legacy_gate(self):
        self.first_eight()
        self.c=self.a.transfer("Q",self.c.revision,"C","B",incident="A unavailable")
        self.assertEqual(sum(v["status"]=="verified" for v in self.projection()["items"].values()),8)
        with self.assertRaises(Rejected):
            self.b.advance("Q",self.c.revision,"B","finish",{},"release1")


if __name__=="__main__":
    unittest.main()
