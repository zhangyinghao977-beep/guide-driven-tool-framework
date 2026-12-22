import json
import unittest
from dataclasses import replace
from pathlib import Path
from graph_query import Graph, QueryService, fixture, prepare, client_order, plan_for, GRANTS

def data():
    return json.loads(Path(__file__).with_name("query_graph_v2.json").read_text(encoding="utf-8"))

class GraphTests(unittest.TestCase):
    def setUp(self):
        self.raw = data()
        self.db = fixture()
        self.req = {"metric_term": "归还笔数", "dimension_term": "总计", "month": "2026-01"}

    def tearDown(self):
        self.db.close()

    def run_query(self, req=None, actor="analyst", raw=None, order=None, **kwargs):
        graph = Graph(self.raw if raw is None else raw)
        req = self.req if req is None else req
        if order is None:
            order = client_order("Q1", req, graph)
        service = QueryService(self.db, graph, **kwargs)
        result = service.query("Q1", req, order, actor)
        return result, service.audit[-1], graph

    def test_field_usage_is_discovered(self):
        order = client_order("Q1", self.req, Graph(self.raw))
        self.assertIn("field.loans.returned_at", order["requirements"]["field"])
        self.assertIn("field.loans.status", order["requirements"]["field"])
        self.assertIn("rule.returned_status", order["requirements"]["predicate"])

    def test_field_rule_filters_real_sql(self):
        result, audit, _ = self.run_query()
        self.assertEqual(result["rows"], [{"value": 3}])
        self.assertIn('"l"."status" = ?', audit["sql"])

    def test_rule_removed_ablation(self):
        self.raw["edges"] = [e for e in self.raw["edges"] if not (
            e["from"] == "field.loans.returned_at" and e["relation"] == "requires_rule")]
        result, audit, _ = self.run_query()
        self.assertEqual(result["rows"], [{"value": 4}])
        self.assertNotIn('"l"."status"', audit["sql"])

    def test_independent_rule_value_change(self):
        self.raw["objects"]["rule.returned_status"]["value"] = "cancelled"
        result, _, _ = self.run_query()
        self.assertEqual(result["rows"], [{"value": 1}])

    def test_field_rule_permission(self):
        grants = {"analyst": replace(GRANTS["analyst"], fields=GRANTS["analyst"].fields - {"field.loans.status"})}
        result, audit, _ = self.run_query(grants=grants)
        self.assertEqual(result["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_join_on_rule(self):
        result, audit, _ = self.run_query({**self.req, "dimension_term": "类别"})
        self.assertEqual(result["rows"], [{"group_key": "Fiction", "value": 1},
                                           {"group_key": "Science", "value": 1}])
        self.assertIn('ON "l"."book_id" = "b"."book_id" AND "b"."active" = ?', audit["sql"])

    def test_join_rule_permission(self):
        grants = {"analyst": replace(GRANTS["analyst"], fields=GRANTS["analyst"].fields - {"field.books.active"})}
        result, audit, _ = self.run_query({**self.req, "dimension_term": "类别"}, grants=grants)
        self.assertEqual(result["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_join_returned_independent(self):
        self.raw["objects"]["rule.active_book"]["value"] = 0
        result, _, _ = self.run_query({**self.req, "dimension_term": "类别"})
        self.assertEqual(result["rows"], [{"group_key": "Fiction", "value": 1}])

    def test_ambiguous_index(self):
        graph = Graph(self.raw)
        options = prepare({**self.req, "metric_term": "借阅"}, graph)
        self.assertEqual(set(options["metric"]), {"metric.loan_count", "metric.distinct_books"})
        result, audit, _ = self.run_query({**self.req, "metric_term": "借阅"})
        self.assertEqual(result["status"], "NEEDS_CLARIFICATION")
        self.assertIsNone(audit["sql"])

    def test_scoped_query(self):
        result, _, _ = self.run_query(actor="north_reader")
        self.assertEqual(result["rows"], [{"value": 1}])

    def test_client_supplied_plan_cannot_remove_rule(self):
        def remove_rule(order):
            plan = plan_for(order)
            plan["requirements"]["predicate"].remove("rule.returned_status")
            return plan
        result, audit, _ = self.run_query(planner=remove_rule)
        self.assertEqual(result["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_scope_cannot_be_removed_by_catalog(self):
        self.raw["edges"] = [e for e in self.raw["edges"] if not (
            e["from"] == "scenario.monthly" and e["to"] == "rule.branch_scope")]
        result, audit, _ = self.run_query()
        self.assertEqual(result["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_conflicting_required_predicates(self):
        self.raw["objects"]["rule.other_status"] = {"kind": "predicate", "operator": "eq",
            "value": "cancelled", "placement": "where"}
        self.raw["edges"].extend([
            {"from": "field.loans.returned_at", "relation": "requires_rule", "to": "rule.other_status"},
            {"from": "rule.other_status", "relation": "predicate_field", "to": "field.loans.status"}])
        result, audit, _ = self.run_query()
        self.assertEqual(result["status"], "CONSTRAINT_CONFLICT")
        self.assertIsNone(audit["sql"])

    def test_bidirectional_guide_tool_index(self):
        graph = Graph(self.raw)
        self.assertIn("tool.inspect", graph.guide_tools("guide.query.main"))
        self.assertIn("guide.query.main", graph.tool_guides("tool.inspect"))
        self.assertIn("guide.query.execute", graph.tool_guides("tool.execute"))
        self.assertNotIn("tool.execute", graph.guide_tools("guide.query.main"))

    def test_tool_reused_by_second_guide(self):
        self.raw["objects"]["guide.lookup.only"] = {"kind": "guide", "guide_type": "main",
            "entry": "prepare_alone", "includes": [],
            "nodes": {"prepare_alone": {"tool": "tool.prepare", "next": {"ready": "finish"}}},
            "terminals": {"finish": ["DONE", None]}}
        graph = Graph(self.raw)
        self.assertEqual(set(graph.tool_guides("tool.prepare")),
                         {"guide.query.main", "guide.lookup.only"})

    def test_registered_tool_refs_used(self):
        self.raw["objects"]["guide.query.main"]["nodes"]["inspect"]["next"]["accepted"] = "rejected"
        result, audit, _ = self.run_query()
        self.assertEqual(result["status"], "WORK_ORDER_REJECTED")
        self.assertIsNone(audit["sql"])

    def test_malformed_guide_contract_rejected(self):
        self.raw["objects"]["guide.query.main"]["nodes"]["inspect"]["next"].pop("clarify")
        with self.assertRaises(ValueError):
            self.run_query()

    def test_runtime_checks_tool_output_contract(self):
        self.raw["objects"]["tool.prepare"]["outputs"]["ready"] = ["wrong_field"]
        result, audit, _ = self.run_query()
        self.assertEqual(result["status"], "GUIDE_EXCEPTION")
        self.assertIsNone(audit["sql"])

    def test_invalid_edge_type_rejected(self):
        self.raw["edges"].append({"from": "table.books", "relation": "requires_rule", "to": "rule.active_book"})
        with self.assertRaises(ValueError):
            Graph(self.raw)

    def test_version_pin(self):
        old_order = client_order("Q1", self.req, Graph(self.raw))
        self.raw["release"] = "future"
        result, audit, _ = self.run_query(order=old_order)
        self.assertEqual(result["status"], "WORK_ORDER_REJECTED")
        self.assertIsNone(audit["sql"])

    def test_receipt_and_audit_separated(self):
        result, audit, _ = self.run_query()
        self.assertNotIn("trace", result)
        self.assertNotIn("rows", audit)
        self.assertNotIn("\'returned\'", audit["sql"])

if __name__ == "__main__":
    unittest.main()
