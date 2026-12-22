import sqlite3
import unittest
from framework import Guide, MainGuide, Node, Step, standard_tool_guide
from reservation import ReservationSubGuide, Rules

class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.rules = Rules("v1", frozenset({"alice"}), frozenset({"09:00", "10:00"}))
        self.request = {"actor": "alice", "slot": "09:00"}

    def tearDown(self):
        self.db.close()

    def run_guide(self, op="q1", request=None, **kwargs):
        sub = ReservationSubGuide(self.rules, self.db, **kwargs)
        return sub, MainGuide(sub.guide()).run(op, self.request if request is None else request)

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]

    def test_success(self):
        sub, r = self.run_guide()
        self.assertEqual((r.status, self.count(), sub.cleaned), ("CONFIRMED", 1, 1))
        self.assertEqual([n for n, _ in r.trace], ["prepare", "propose", "inspect", "execute", "receipt"])

    def test_incomplete(self):
        sub, r = self.run_guide(request={"actor": "alice"})
        self.assertEqual((r.status, self.count(), sub.cleaned), ("NEEDS_CLARIFICATION", 0, 0))

    def test_denied(self):
        sub, r = self.run_guide(request={"actor": "bob", "slot": "09:00"})
        self.assertEqual((r.status, self.count(), sub.cleaned), ("DENIED", 0, 0))

    def test_planner_changes_intent(self):
        _, r = self.run_guide(planner=lambda m: {"slot": "10:00"})
        self.assertEqual((r.status, self.count()), ("DENIED", 0))

    def test_planner_attempts_extra_permission(self):
        _, r = self.run_guide(planner=lambda m: {"slot": "09:00", "admin": True})
        self.assertEqual((r.status, self.count()), ("DENIED", 0))

    def test_slot_collision(self):
        self.run_guide()
        sub, r = self.run_guide(op="q2")
        self.assertEqual((r.status, self.count(), sub.cleaned), ("CONFLICT", 1, 1))

    def test_same_operation_id_replay(self):
        self.run_guide()
        _, r = self.run_guide()
        self.assertEqual((r.status, self.count()), ("CONFIRMED", 1))

    def test_same_id_different_request(self):
        self.run_guide()
        _, r = self.run_guide(request={"actor": "alice", "slot": "10:00"})
        self.assertEqual((r.status, self.count()), ("CONFLICT", 1))

    def test_timeout_before_insert(self):
        sub, r = self.run_guide(fault="before_commit")
        self.assertEqual((r.status, self.count(), sub.cleaned), ("DISPATCH_ABNORMAL", 0, 1))
        self.assertEqual(sub.readback("q1", "alice", "09:00"), "UNCONFIRMED")

    def test_timeout_after_insert(self):
        sub, r = self.run_guide(fault="after_commit")
        self.assertEqual((r.status, self.count(), sub.cleaned), ("DISPATCH_ABNORMAL", 1, 1))
        self.assertEqual(sub.readback("q1", "alice", "09:00"), "CONFIRMED")
        self.assertEqual(sub.readback("q1", "bob", "09:00"), "DENIED")

class CoreTests(unittest.TestCase):
    def test_undefined_transition(self):
        g = Guide("x", {"x": Node(lambda c: Step("unexpected"), {"ok": "end"})},
                  {"end": ("DONE", None)})
        self.assertEqual(MainGuide(g).run("id", {}).status, "GUIDE_EXCEPTION")

    def test_finally_hook_after_error(self):
        calls = []
        def boom(c):
            raise RuntimeError("example failure")
        g = Guide("x", {"x": Node(boom, {"failed": "end"}, {RuntimeError: "failed"},
                                  finally_run=lambda c: calls.append("cleaned"))},
                  {"end": ("HANDOFF", "review")})
        self.assertEqual(MainGuide(g).run("id", {}).status, "HANDOFF")
        self.assertEqual(calls, ["cleaned"])

    def test_cleanup_failure_not_reported_as_success(self):
        def boom(c):
            raise RuntimeError("cleanup failure")
        g = Guide("x", {"x": Node(lambda c: Step("ok"), {"ok": "end"}, finally_run=boom)},
                  {"end": ("DONE", None)})
        self.assertEqual(MainGuide(g).run("id", {}).status, "GUIDE_EXCEPTION")

    def test_loop_bounded(self):
        g = Guide("x", {"x": Node(lambda c: Step("again"), {"again": "x"})}, {})
        r = MainGuide(g, max_steps=3).run("id", {})
        self.assertEqual((r.status, len(r.trace)), ("STEP_BUDGET_EXHAUSTED", 3))

    def test_standard_template_with_catalog(self):
        titles = {"Paper Boat"}
        guide = standard_tool_guide(
            prepare=lambda c: Step("ready" if isinstance(c["request"].get("title"), str) else "clarify"),
            propose=lambda c: Step("proposed", {"title": c["request"]["title"]}),
            inspect=lambda c: Step("accepted" if c["title"] in titles else "deny"),
            execute=lambda c: Step("executed", {"matched": c["title"]}),
            check_receipt=lambda c: Step("confirmed" if c["matched"] in titles else "unconfirmed"),
        )
        self.assertEqual(MainGuide(guide).run("r1", {"title": "Paper Boat"}).status, "CONFIRMED")
        self.assertEqual(MainGuide(guide).run("r2", {"title": "Unknown"}).status, "DENIED")
        self.assertEqual(MainGuide(guide).run("r3", {}).status, "NEEDS_CLARIFICATION")

    def test_read_only_adapter(self):
        # An independent two-node fictional library operation uses the same runner.
        g = Guide("prepare", {
            "prepare": Node(lambda c: Step("ok", {"lookup": c["request"]["title"]}), {"ok": "lookup"}),
            "lookup": Node(lambda c: Step("found" if c["lookup"] == "Paper Boat" else "not_found"),
                           {"found": "yes", "not_found": "no"}),
        }, {"yes": ("FOUND", None), "no": ("NOT_FOUND", None)})
        self.assertEqual(MainGuide(g).run("id1", {"title": "Paper Boat"}).status, "FOUND")
        self.assertEqual(MainGuide(g).run("id2", {"title": "Unknown"}).status, "NOT_FOUND")

if __name__ == "__main__":
    unittest.main()
