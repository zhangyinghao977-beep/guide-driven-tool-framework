import copy
import unittest
from dataclasses import replace
from data_query import (load_knowledge, fixture, prepare, inspect, client_work_order,
                        QueryService, GRANTS, canonical_plan)

class QueryTests(unittest.TestCase):
    def setUp(self):
        self.k = load_knowledge()
        self.db = fixture()
        self.req = {"metric_term": "借阅笔数", "dimension_term": "分馆", "month": "2026-01"}

    def tearDown(self):
        self.db.close()

    def query(self, request=None, actor="analyst", question_id="Q1", order=None, **kwargs):
        request = self.req if request is None else request
        service = QueryService(self.db, self.k, **kwargs)
        if order is None:
            order = client_work_order(question_id, request, self.k)
        result = service.query(question_id=question_id, request=request, work_order=order, actor=actor)
        return result, service.audit[-1]

    def test_aggregate(self):
        out, audit = self.query()
        self.assertEqual(out["rows"], [{"group_key": "North", "value": 3}, {"group_key": "South", "value": 2}])
        self.assertIn("GROUP BY l.branch", audit["sql"])
        self.assertNotIn("January", audit["sql"])

    def test_join(self):
        out, audit = self.query({**self.req, "dimension_term": "类别"})
        self.assertEqual(out["rows"], [{"group_key": "Fiction", "value": 3}, {"group_key": "Science", "value": 2}])
        self.assertIn("JOIN books b ON l.book_id = b.book_id", audit["sql"])

    def test_distinct(self):
        out, _ = self.query({**self.req, "metric_term": "不同图书数", "dimension_term": "总计"})
        self.assertEqual(out["rows"], [{"value": 3}])

    def test_ambiguous_symbol(self):
        req = {**self.req, "metric_term": "借阅"}
        self.assertEqual(prepare(req, self.k)["metric"], ("loan_count", "distinct_books"))
        out, audit = self.query(req)
        self.assertEqual(out["status"], "NEEDS_CLARIFICATION")
        self.assertIsNone(audit["sql"])

    def test_confirmed_choice(self):
        out, _ = self.query({**self.req, "metric_term": "借阅", "metric_choice": "distinct_books",
                             "dimension_term": "总计"})
        self.assertEqual(out["rows"], [{"value": 3}])

    def test_missing_month(self):
        out, audit = self.query({"metric_term": "借阅笔数", "dimension_term": "总计"})
        self.assertEqual(out["status"], "NEEDS_CLARIFICATION")
        self.assertIsNone(audit["sql"])

    def test_injection_as_parameter_rejected(self):
        out, audit = self.query({**self.req, "month": "2026-01' OR 1=1"})
        self.assertEqual(out["status"], "NEEDS_CLARIFICATION")
        self.assertIsNone(audit["sql"])

    def test_row_scope(self):
        out, _ = self.query(actor="north_reader")
        self.assertEqual(out["rows"], [{"group_key": "North", "value": 3}])

    def test_denied_group(self):
        out, audit = self.query({**self.req, "dimension_term": "类别"}, actor="north_reader")
        self.assertEqual(out["status"], "DENIED")
        self.assertNotIn("rows", out)
        self.assertIsNone(audit["sql"])

    def test_unknown_actor(self):
        out, audit = self.query(actor="unknown")
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_black_white_conflict(self):
        grants = {"analyst": replace(GRANTS["analyst"], forbidden=frozenset({"loans.branch"}))}
        out, audit = self.query(grants=grants)
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_missing_base_field(self):
        grants = {"analyst": replace(GRANTS["analyst"], fields=GRANTS["analyst"].fields-{"books.category"})}
        out, _ = self.query({**self.req, "dimension_term": "类别"}, grants=grants)
        self.assertEqual(out["status"], "DENIED")

    def test_work_order_question_id(self):
        order = client_work_order("wrong", self.req, self.k)
        out, audit = self.query(order=order)
        self.assertEqual(out["status"], "WORK_ORDER_REJECTED")
        self.assertIsNone(audit["sql"])

    def test_work_order_stale_release(self):
        order = client_work_order("Q1", self.req, self.k)
        self.k["release"] = "next-version"
        out, audit = self.query(order=order)
        self.assertEqual(out["status"], "WORK_ORDER_REJECTED")
        self.assertIsNone(audit["sql"])

    def test_untrusted_proposal(self):
        out, audit = self.query(planner=lambda o: {**canonical_plan(o), "column": "member_id"})
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_untrusted_proposal_joins(self):
        out, audit = self.query(planner=lambda o: {**canonical_plan(o), "relationship": "another_relationship"})
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_unsupported_relationship(self):
        self.k["relationships"]["loan_book"]["cardinality"] = "one-to-many"
        out, audit = self.query({**self.req, "dimension_term": "类别"})
        self.assertEqual(out["status"], "GUIDE_EXCEPTION")
        self.assertIsNone(audit["sql"])

    def test_registered_guide_is_read(self):
        self.k["main_guide"]["nodes"]["inspect"]["accepted"] = "denied"
        out, audit = self.query()
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_audit_no_results(self):
        out, audit = self.query()
        self.assertEqual(out["question_id"], "Q1")
        self.assertNotIn("trace", out)
        self.assertNotIn("rows", audit)
        self.assertNotIn("North", audit["sql"])

    def test_zero_rows_distinct_from_denial(self):
        out, audit = self.query({**self.req, "month": "2025-01"})
        self.assertEqual((out["status"], out["rows"]), ("CONFIRMED", []))
        self.assertIsNotNone(audit["sql"])

    def test_group_limit_not_applied(self):
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.executemany("INSERT INTO books VALUES (?,?,?)",
                [(i, f"category-{i}", "Example") for i in range(100, 125)])
            self.db.executemany("INSERT INTO loans VALUES (?,?,?,?,?)",
                [(i, i, "North", "2026-01", "fixture-x") for i in range(100, 125)])
        self.db.execute("PRAGMA query_only=ON")
        out, audit = self.query({**self.req, "dimension_term": "类别"})
        self.assertEqual(len(out["rows"]), 27)
        self.assertNotIn("LIMIT", audit["sql"])

if __name__ == "__main__":
    unittest.main()
