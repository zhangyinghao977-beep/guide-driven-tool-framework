from knowledge_catalog import load_catalog
import unittest
from dataclasses import replace
from pathlib import Path
from graph_query import Graph, QueryService, client_order, plan_for
from query_extensions import fixture, EXT_GRANTS

class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.raw = load_catalog(Path(__file__).with_name("query_graph_v3.json"))
        self.db = fixture()
        self.reqs = {"metric_term": "曾催还的借阅笔数", "dimension_term": "总计", "month": "2026-01"}
    def tearDown(self):
        self.db.close()
    def query(self, request=None, actor="analyst", **kwargs):
        req = self.reqs if request is None else request
        graph = Graph(self.raw)
        service = QueryService(self.db, graph, grants=kwargs.pop("grants", EXT_GRANTS), **kwargs)
        out = service.query("X", req, client_order("X", req, graph), actor)
        return out, service.audit[-1]

    def test_existence_vs_plain_join(self):
        naive = self.db.execute("""SELECT COUNT(l.loan_id) FROM loans l JOIN loan_notes n
            ON l.loan_id=n.loan_id WHERE l.month=? AND n.note_kind=?""", ("2026-01","reminder")).fetchone()[0]
        out, audit = self.query()
        self.assertEqual((naive, out["rows"]), (5, [{"value": 3}]))
        self.assertIn("EXISTS (SELECT 1", audit["sql"])

    def test_compound_where_and_exists(self):
        out, audit = self.query({**self.reqs,"metric_term":"曾催还且归还的借阅笔数"})
        self.assertEqual(out["rows"], [{"value":2}])
        self.assertIn('"l"."status" = ?', audit["sql"])
        self.assertIn('"n"."note_kind" = ?', audit["sql"])

    def test_compound_joins_and_rules(self):
        out, audit = self.query({**self.reqs,"metric_term":"曾催还且归还的借阅笔数","dimension_term":"类别"})
        self.assertEqual(out["rows"], [{"group_key":"Fiction","value":1}])
        self.assertIn('JOIN "books"', audit["sql"])
        self.assertIn('EXISTS (SELECT 1 FROM "loan_notes"', audit["sql"])
        self.assertIn('"b"."active" = ?', audit["sql"])

    def test_duplicate_child_rows_no_inflation(self):
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.execute("INSERT INTO loan_notes VALUES (100,1,'reminder')")
        self.db.execute("PRAGMA query_only=ON")
        out, _ = self.query()
        self.assertEqual(out["rows"], [{"value":3}])

    def test_child_status_rule_removal_control(self):
        self.raw["edges"] = [e for e in self.raw["edges"] if not
            (e["from"]=="join.loan_reminders" and e["relation"]=="requires_rule")]
        out, _ = self.query()
        self.assertEqual(out["rows"], [{"value":4}]) # includes the inspection-only loan

    def test_child_field_permissions(self):
        grants = {**EXT_GRANTS, "analyst": replace(EXT_GRANTS["analyst"],
            fields=EXT_GRANTS["analyst"].fields - {"field.loan_notes.note_kind"})}
        out, audit = self.query(grants=grants)
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_must_use_but_banned(self):
        grants = {**EXT_GRANTS, "analyst": replace(EXT_GRANTS["analyst"],
            banned=frozenset({"field.loan_notes.note_kind"}))}
        out, audit = self.query(grants=grants)
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_branch_scope_is_not_broadened_by_join(self):
        out, _ = self.query(actor="north_note_reader")
        self.assertEqual(out["rows"], [{"value":2}])

    def test_scope_without_child_access(self):
        out, audit = self.query(actor="north_reader")
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_untrusted_plan_cannot_turn_exists_into_unconstrained_count(self):
        def wrong(order):
            p = plan_for(order)
            p["requirements"]["join"] = []
            return p
        out, audit = self.query(planner=wrong)
        self.assertEqual(out["status"], "DENIED")
        self.assertIsNone(audit["sql"])

    def test_unsupported_one_to_many_join_fails_closed(self):
        self.raw["objects"]["join.loan_reminders"]["join_type"]="inner"
        out, audit = self.query()
        self.assertEqual(out["status"], "GUIDE_EXCEPTION")
        self.assertIsNone(audit["sql"])

if __name__ == "__main__":
    unittest.main()
