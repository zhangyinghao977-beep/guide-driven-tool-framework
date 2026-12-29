"""Small independent regression for the exact combined counterexample."""
import argparse
from contextlib import closing
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--resource-root", type=Path, required=True)
    args, remaining = parser.parse_known_args()
    sys.path.insert(0, str(args.resource_root.resolve()))
    sys.argv = [sys.argv[0], *remaining]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dlc04.pool import Pool, Reading, Receipt
from run_followup_tests import NoticeEvent, ReceiptEvent, run_wtn_pool_check
from dispatch_valid_head_probe import DispatchFixture, run_group


class BoundaryTests(unittest.TestCase):
    def test_negative_control_arrival_dispatch(self):
        n1 = NoticeEvent("N1", None, "weekly", "Tuesday")
        n2 = NoticeEvent("N2", "N1", "weekly", "Thursday")
        n3 = NoticeEvent("N3", "N2", "weekly", "Tuesday")
        result = run_wtn_pool_check(Pool, Reading, Receipt, "negative", [n1, n3, n2],
                                    ReceiptEvent("C2", "weekly", "projector", "N2", "Thursday"))
        self.assertEqual(result["current_notice"], "N3")
        self.assertEqual(result["c2_pool_result"], "acquired")
        self.assertEqual(result["pool_current_status_after_C2"], "open")

    def test_all_three_out_of_order_permutations_and_other_branches(self):
        for group in ("missing_or_late_predecessor", "valid_then_replaced",
                      "valid_without_replacement", "queued_then_replaced", "independent_scope",
                      "confirmed_then_commit", "confirmed_then_abort_busy",
                      "confirmed_then_abort_granted"):
            with self.subTest(group=group):
                result = run_group(group, 6)
                self.assertEqual(result["passed"], 6)
                if group == "missing_or_late_predecessor":
                    self.assertEqual(result["old_requests"], 0)

    def test_unregistered_projector_opt_in_fails_closed(self):
        with closing(Pool("configuration", handshake=True)) as p:
            d = DispatchFixture(p, "scope", projector_notices={"N1"})
            with self.assertRaises(ValueError):
                d.ingest(d.notices()["N1"])
            self.assertEqual(d.dispatched, [])
            self.assertFalse(p.owners)


if __name__ == "__main__":
    unittest.main(verbosity=2)
