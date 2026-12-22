import sqlite3
import unittest
from routing_example import load_routing_graph, RoutingService
from registered_reservation import load_reservation_graph, run_registered
from reservation import ReservationSubGuide, Rules

class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.g = load_routing_graph()
    def route(self, inputs, **kwargs):
        return RoutingService(self.g, **kwargs).route("x", [{"field":f,"text":s} for f,s in inputs])

    def test_different_words_same_category(self):
        out = self.route([("item_name","Laptop charger"),("description","Power adapter")])
        self.assertEqual((out["status"],out["category"],len(out["evidence"])),("SUGGESTED","category.power",2))

    def test_similar_words_different_categories(self):
        self.assertEqual(self.route([("item_name","Book repair")])["category"],"category.book_repair")
        self.assertEqual(self.route([("description","Device repair")])["category"],"category.device_repair")

    def test_do_not_combine_across_fields(self):
        out = self.route([("item_name","Laptop"),("description","charger")])
        self.assertEqual(out["status"],"NEEDS_REVIEW")
        self.assertNotIn("category",out)

    def test_conflicting_evidence(self):
        out = self.route([("item_name","Book repair"),("description","Device repair")])
        self.assertEqual(out["status"],"NEEDS_REVIEW")
        self.assertNotIn("category",out)

    def test_wrong_source_role(self):
        out = self.route([("supplier_name","Power adapter")])
        self.assertEqual(out["status"],"NEEDS_REVIEW")

    def test_proposal_cannot_override_category(self):
        out = self.route([("description","Book repair")], proposer=lambda c:{**c,"category":"category.power"})
        self.assertEqual(out["status"],"NEEDS_REVIEW")

    def test_back_reference(self):
        self.assertIn("guide.routing.main",self.g.tool_guides("tool.routing.prepare"))

class RegisteredReservationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.graph = load_reservation_graph()
        self.rules = Rules("v1",frozenset({"alice"}),frozenset({"09:00","10:00"}))
        self.req = {"actor":"alice","slot":"09:00"}

    def tearDown(self):
        self.db.close()

    def test_registered_success_and_finally(self):
        sub = ReservationSubGuide(self.rules,self.db)
        out = run_registered(sub,self.graph,"q",self.req)
        self.assertEqual((out.status,sub.cleaned),("CONFIRMED",1))

    def test_registered_timeout_and_finally(self):
        sub = ReservationSubGuide(self.rules,self.db,fault="after_commit")
        out = run_registered(sub,self.graph,"q",self.req)
        self.assertEqual((out.status,sub.cleaned),("DISPATCH_ABNORMAL",1))
        self.assertEqual(sub.readback("q","alice","09:00"),"CONFIRMED")

    def test_registered_denial(self):
        sub = ReservationSubGuide(self.rules,self.db)
        out = run_registered(sub,self.graph,"q",{"actor":"bob","slot":"09:00"})
        self.assertEqual((out.status,sub.cleaned),("DENIED",0))

    def test_back_reference(self):
        self.assertIn("guide.reservation.execute",self.graph.tool_guides("tool.reservation.execute"))

    def test_registered_finally_reverse_reference(self):
        self.assertIn("guide.reservation.execute",self.graph.tool_guides("tool.reservation.cleanup"))
        self.assertIn("tool.reservation.cleanup",self.graph.guide_tools("guide.reservation.execute"))

if __name__ == "__main__":
    unittest.main()
