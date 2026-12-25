"""Small client-side contract fixtures over the real public query service.

The limited grammar is only a deterministic adapter example, not a general
natural-language translator or the original business application's parser.
"""
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve()
for parent in ROOT.parents:
    if (parent / "prototype" / "query_extensions.py").is_file():
        sys.path.insert(0, str(parent / "prototype"))
        break
from graph_query import QueryService, client_order
from query_extensions import load_graph, fixture, EXT_GRANTS


def translate_fixture(raw):
    # Only the registered two-slot grammar is accepted; no silent suffix loss.
    parts = re.split(r"[,，、]", raw)
    if len(parts) != 2 or not all(p.strip() for p in parts):
        raise ValueError("unrecognized fixture grammar")
    metric, dimension = (p.strip() for p in parts)
    return {"metric_term": metric, "dimension_term": dimension, "month": "2026-01"}


class ClientContract(unittest.TestCase):
    def setUp(self):
        self.graph = load_graph()
        self.db = fixture()
        self.addCleanup(self.db.close)
        self.service = QueryService(self.db, self.graph, grants=EXT_GRANTS)

    def test_enumeration_comma_does_not_swallow_a_changed_slot(self):
        original = translate_fixture("归还笔数,总计")
        old_order = client_order("Q1", original, self.graph)
        for sep in (",", "，", "、"):
            changed = translate_fixture("归还笔数" + sep + "类别")
            self.assertEqual(changed["dimension_term"], "类别")
            stale = self.service.query("Q1", changed, old_order, "analyst")
            self.assertEqual(stale["status"], "WORK_ORDER_REJECTED")
            self.assertIsNone(self.service.audit[-1]["sql"])
            updated = client_order("Q1", changed, self.graph)
            self.assertNotEqual(old_order["dimension"], updated["dimension"])
            done = self.service.query("Q1", changed, updated, "analyst")
            self.assertEqual(done["status"], "CONFIRMED")
            self.assertTrue(done["rows"])
        with self.assertRaises(ValueError):
            translate_fixture("归还笔数、类别、分馆")

    def test_pause_receipts_separate_material_repair_from_user_clarification(self):
        old = translate_fixture("归还笔数,总计")
        stale = client_order("Q2", old, self.graph)
        changed = translate_fixture("归还笔数、类别")
        repair = self.service.query("Q2", changed, stale, "analyst")
        self.assertEqual((repair["status"], repair["next_action"]),
                         ("WORK_ORDER_REJECTED", "prepare_again"))
        self.assertIsNone(self.service.audit[-1]["sql"])
        ambiguous = translate_fixture("借阅、类别")
        clarify = self.service.query("Q3", ambiguous, None, "analyst")
        self.assertEqual((clarify["status"], clarify["next_action"]),
                         ("NEEDS_CLARIFICATION", "confirm_request"))
        self.assertIsNone(self.service.audit[-1]["sql"])


if __name__ == "__main__":
    unittest.main()
