"""Deterministic boundary checks, separate from the original small probe."""
import threading
import unittest
from exp_a_tuple_auth import AuthStore


class RevocationBoundary(unittest.TestCase):
    def test_revoke_between_precheck_and_execution(self):
        auth = AuthStore()
        prepared = threading.Event()
        resume = threading.Event()
        results = []
        def worker():
            receipt = auth.precheck_tuple("user_01", "CompanyB", "detail")["receipt"]
            prepared.set()
            if resume.wait(5):
                results.append(auth.execute_with_receipt(receipt))
        t = threading.Thread(target=worker)
        t.start()
        try:
            self.assertTrue(prepared.wait(5))
            auth.revoke("user_01", "CompanyB", "detail")
        finally:
            resume.set()
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(results, [{"status": "REVOKED", "rows": None}])


if __name__ == "__main__":
    unittest.main()
