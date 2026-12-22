import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from recovery_ledger import Ledger,Rejected,SyntheticService

POLICY=json.loads((Path(__file__).parent/"fixtures/recovery_policy.json").read_text())
def proof(qid,kind): return {"qid":qid,"kind":kind,"source":"trusted-test-fixture"}
class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.path=Path(self.tmp.name)/"journal.db"
        self.effect_path=Path(self.tmp.name)/"side_effect.db"
        self.a=Ledger(self.path,{"A","B"},{"coordinator"})
        self.a.create("Q","A","release1",POLICY)
    def tearDown(self):
        self.a.close();self.tmp.cleanup()
    def step(self,ledger,c,actor,action,kind,ref="release1"):
        return ledger.advance(c.qid,c.revision,actor,action,proof(c.qid,kind),ref)
    def pending(self):
        ready=self.step(self.a,self.a.read("Q"),"A","accept_read","read_confirmed")
        return self.step(self.a,ready,"A","dispatch_intent","access_checked")

    def test_effect_committed_before_crash_handoff_reconciles_no_repeat(self):
        pending=self.pending()
        service=SyntheticService(self.effect_path)
        try:
            service.send("Q") # external commit, no receipt journaled
            # New individual opens the same journal independently.
            b=Ledger(self.path,{"A","B"},{"coordinator"})
            try:
                with self.assertRaises(Rejected):
                    b.transfer("Q",pending.revision,"B","B")
                c=b.transfer("Q",pending.revision,"coordinator","B",incident="fixture A unavailable")
                with self.assertRaises(Rejected):
                    self.step(self.a,pending,"A","record_receipt","authoritative_present")
                with self.assertRaises(Rejected):
                    self.step(b,c,"B","dispatch_intent","access_checked")
                c=b.advance("Q",c.revision,"B","record_receipt",service.readback("Q"),"release1")
                c=self.step(b,c,"B","finish","next_step_verified")
                self.assertEqual((c.state,service.count("Q")),("done",1))
                self.assertEqual([r[4] for r in b.history("Q")],
                    ["create","accept_read","dispatch_intent","authorized_takeover","record_receipt","finish"])
            finally: b.close()
        finally: service.close()

    def test_absence_not_definitely_unsent(self):
        c=self.pending()
        service=SyntheticService(self.effect_path)
        try:
            self.assertEqual(service.readback("Q")["kind"],"unknown")
            c=self.a.transfer("Q",c.revision,"A","B")
            with self.assertRaises(Rejected):
                self.a.advance("Q",c.revision,"B","record_definitely_not_sent",service.readback("Q"),"release1")
            c=self.step(self.a,c,"B","wait","unknown")
            self.assertEqual(c.state,"pending")
            c=self.step(self.a,c,"B","escalate","unknown")
            self.assertEqual((c.state,service.count("Q")),("review",0))
        finally: service.close()

    def test_authoritative_non_dispatch_allows_revalidate(self):
        c=self.pending()
        c=self.step(self.a,c,"A","record_definitely_not_sent","definitely_not_sent")
        self.assertEqual(c.state,"ready")
        c=self.a.transfer("Q",c.revision,"A","B")
        with self.assertRaises(Rejected):
            self.step(self.a,c,"B","dispatch_intent","access_checked","release2")
        c=self.step(self.a,c,"B","review","reference_changed","release2")
        self.assertEqual(c.state,"review")

    def test_read_only_repeat_and_normal_handoff(self):
        c=self.step(self.a,self.a.read("Q"),"A","repeat_read","read_unknown")
        c=self.step(self.a,c,"A","accept_read","read_confirmed")
        c=self.a.transfer("Q",c.revision,"A","B")
        self.assertEqual(c.state,"ready")
        with self.assertRaises(Rejected):
            self.step(self.a,c,"A","dispatch_intent","access_checked")
        self.assertNotIn("repeat_read",self.a.choices("Q","B"))

    def test_same_engine_different_registered_policy(self):
        old=self.pending()
        variant=copy.deepcopy(POLICY)
        variant["release"]="fictional-recovery-v2"
        del variant["states"]["pending"]["wait"]
        variant["states"]["pending"]["handoff_to_specialist"]={"evidence":"unknown","next":"review","same_reference":False}
        c=self.a.create("Q2","A","release2",variant)
        c=self.step(self.a,c,"A","accept_read","read_confirmed","release2")
        c=self.step(self.a,c,"A","dispatch_intent","access_checked","release2")
        self.assertIn("wait",self.a.choices("Q","A"))
        self.assertNotIn("wait",self.a.choices("Q2","A"))
        c=self.step(self.a,c,"A","handoff_to_specialist","unknown","release2")
        self.assertEqual(c.state,"review")
        self.assertEqual(self.a.read("Q"),old)

    def test_cross_question_proof_rejected(self):
        c=self.pending()
        with self.assertRaises(Rejected):
            self.a.advance("Q",c.revision,"A","record_receipt",proof("OTHER","authoritative_present"),"release1")
        self.assertEqual(self.a.read("Q"),c)

if __name__=="__main__":
    unittest.main()

