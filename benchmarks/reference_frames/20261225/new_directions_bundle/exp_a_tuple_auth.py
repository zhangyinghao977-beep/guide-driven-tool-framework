"""Experiment A: company x action tuple binding & post-precheck revocation.

Stdlib-only isolated synthetic prototype. Zero external dependencies.
"""
from collections import Counter
import itertools
import threading
import time


class AuthStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._epoch = 1
        self._grants = {
            "user_01": {
                ("CompanyA", "summary"),
                ("CompanyB", "summary"),
                ("CompanyB", "detail"),
            }
        }
        self._data = {
            ("CompanyA", "summary"): [{"company": "CompanyA", "total": 1200}],
            ("CompanyA", "detail"): [{"company": "CompanyA", "invoice": "S-1001", "amount": 1200}],
            ("CompanyB", "summary"): [{"company": "CompanyB", "total": 3400}],
            ("CompanyB", "detail"): [{"company": "CompanyB", "invoice": "S-2001", "amount": 3400}],
        }

    def snapshot_grants(self, user):
        with self._lock:
            return self._epoch, frozenset(self._grants.get(user, ()))

    def precheck_tuple(self, user, company, action):
        epoch, grants = self.snapshot_grants(user)
        if (company, action) not in grants:
            return {"status": "AUTH_DENIED", "receipt": None}
        return {
            "status": "PRECHECK_OK",
            "receipt": {"user": user, "company": company, "action": action, "epoch": epoch},
        }

    def execute_naive_union(self, user, company, action):
        # Deliberately buggy baseline: independent union of companies x actions
        _, grants = self.snapshot_grants(user)
        allowed_companies = {c for c, _ in grants}
        allowed_actions = {a for _, a in grants}
        if company in allowed_companies and action in allowed_actions:
            return {"status": "OK", "rows": self._data[(company, action)]}
        return {"status": "AUTH_DENIED", "rows": None}

    def execute_with_receipt(self, receipt, trust_stale_receipt=False):
        if receipt is None:
            return {"status": "AUTH_DENIED", "rows": None}
        user = receipt["user"]
        company = receipt["company"]
        action = receipt["action"]
        issued_epoch = receipt["epoch"]
        if trust_stale_receipt:
            return {"status": "OK", "rows": self._data[(company, action)]}
        with self._lock:
            live_grants = self._grants.get(user, frozenset())
            if (company, action) not in live_grants:
                return {
                    "status": "REVOKED" if issued_epoch < self._epoch else "AUTH_DENIED",
                    "rows": None,
                }
            if issued_epoch != self._epoch:
                return {"status": "STALE_EPOCH", "rows": None}
            return {"status": "OK", "rows": self._data[(company, action)]}

    def revoke(self, user, company, action):
        with self._lock:
            self._grants[user].discard((company, action))
            self._epoch += 1
            return self._epoch


def run():
    auth = AuthStore()
    combos = list(itertools.product(["CompanyA", "CompanyB"], ["summary", "detail"]))
    expected = {
        ("CompanyA", "summary"): "OK",
        ("CompanyA", "detail"): "AUTH_DENIED",
        ("CompanyB", "summary"): "OK",
        ("CompanyB", "detail"): "OK",
    }

    naive_leaks = 0
    tuple_leaks = 0
    for company, action in combos:
        r_naive = auth.execute_naive_union("user_01", company, action)
        r_pre = auth.precheck_tuple("user_01", company, action)
        r_tuple = auth.execute_with_receipt(r_pre["receipt"])
        if r_naive["status"] == "OK" and expected[(company, action)] == "AUTH_DENIED":
            naive_leaks += 1
        if r_tuple["status"] == "OK" and expected[(company, action)] == "AUTH_DENIED":
            tuple_leaks += 1

    pre_b_detail = auth.precheck_tuple("user_01", "CompanyB", "detail")
    assert pre_b_detail["status"] == "PRECHECK_OK"
    new_epoch = auth.revoke("user_01", "CompanyB", "detail")
    stale_res = auth.execute_with_receipt(pre_b_detail["receipt"], trust_stale_receipt=True)
    safe_res = auth.execute_with_receipt(pre_b_detail["receipt"], trust_stale_receipt=False)
    fresh_b_summary = auth.execute_with_receipt(
        auth.precheck_tuple("user_01", "CompanyB", "summary")["receipt"]
    )

    auth_r = AuthStore()
    race_counts = Counter()

    def worker():
        for _ in range(100):
            pre = auth_r.precheck_tuple("user_01", "CompanyB", "detail")
            if pre["status"] != "PRECHECK_OK":
                race_counts["PRECHECK_DENIED"] += 1
                continue
            res = auth_r.execute_with_receipt(pre["receipt"])
            race_counts[res["status"]] += 1

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    time.sleep(0.0005)
    auth_r.revoke("user_01", "CompanyB", "detail")
    for t in threads:
        t.join()

    post_revoke = auth_r.execute_with_receipt(
        {"user": "user_01", "company": "CompanyB", "action": "detail", "epoch": 1}
    )
    assert naive_leaks == 1 and tuple_leaks == 0
    assert stale_res["status"] == "OK" and safe_res["status"] == "REVOKED"
    assert fresh_b_summary["status"] == "OK" and post_revoke["status"] == "REVOKED"

    return {
        "naive_union_leaks": naive_leaks,
        "tuple_bound_leaks": tuple_leaks,
        "epoch_after_revoke": new_epoch,
        "stale_receipt_status": stale_res["status"],
        "live_recheck_status": safe_res["status"],
        "untouched_grant_fresh_status": fresh_b_summary["status"],
        "concurrent_race_counts": dict(sorted(race_counts.items())),
        "post_revoke_status": post_revoke["status"],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, ensure_ascii=False))
