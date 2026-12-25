"""Experiment C: External write-unknown crash/timeout & read-back idempotency.

Stdlib-only isolated synthetic prototype. Zero external dependencies.
"""
from collections import Counter
import hashlib
import json
import random


class UnreliableAttachmentService:
    def __init__(self):
        self.rows = []
        self.next_id = 1

    def read_back(self, idem_key):
        matches = [r for r in self.rows if r["idem_key"] == idem_key]
        if not matches:
            return {"status": "ABSENT", "count": 0, "file_hash": None}
        if len(matches) == 1:
            return {"status": "PRESENT", "count": 1, "file_hash": matches[0]["file_hash"]}
        return {"status": "DUPLICATE_ANOMALY", "count": len(matches), "file_hash": None}

    def attach_blind(self, record_id, idem_key, file_hash, fault):
        if fault == "drop_before_commit":
            raise TimeoutError("timeout before commit")
        self.rows.append({
            "id": self.next_id, "record_id": record_id,
            "idem_key": idem_key, "file_hash": file_hash,
        })
        self.next_id += 1
        if fault == "drop_after_commit":
            raise TimeoutError("timeout after commit")
        return {"status": "COMMITTED"}

    def attach_with_idem_check(self, record_id, idem_key, file_hash, fault):
        if fault == "corrupt_remote_existing":
            self.rows.append({
                "id": self.next_id, "record_id": record_id,
                "idem_key": idem_key, "file_hash": "CORRUPT_" + file_hash[:8],
            })
            self.next_id += 1
            raise TimeoutError("remote hash conflict / ambiguous timeout")
        if fault == "drop_before_commit":
            raise TimeoutError("timeout before commit")
        self.rows.append({
            "id": self.next_id, "record_id": record_id,
            "idem_key": idem_key, "file_hash": file_hash,
        })
        self.next_id += 1
        if fault == "drop_after_commit":
            raise TimeoutError("timeout after commit")
        return {"status": "COMMITTED"}


def run(n_trials=200, seed=20261225):
    faults = ["none", "drop_before_commit", "drop_after_commit", "corrupt_remote_existing"]

    # 1. Naive blind retry on timeout (first 3 fault classes)
    rng1 = random.Random(seed)
    naive_svc = UnreliableAttachmentService()
    naive_dups = 0
    naive_dropped = 0
    for i in range(n_trials):
        fault = rng1.choice(faults[:3])
        key = f"k_{i}"
        fhash = hashlib.sha256(f"doc_{i}".encode()).hexdigest()[:16]
        try:
            naive_svc.attach_blind(f"rec_{i}", key, fhash, fault)
        except TimeoutError:
            naive_svc.attach_blind(f"rec_{i}", key, fhash, "none")
        cnt = sum(1 for r in naive_svc.rows if r["idem_key"] == key)
        if cnt > 1:
            naive_dups += 1
        elif cnt == 0:
            naive_dropped += 1

    # 2. Read-back-first recovery across all 4 fault classes
    rng2 = random.Random(seed)
    safe_svc = UnreliableAttachmentService()
    safe_outcomes = Counter()
    safe_dups = 0
    safe_silent_drops = 0

    for i in range(n_trials):
        fault = rng2.choice(faults)
        key = f"s_{i}"
        fhash = hashlib.sha256(f"doc_{i}".encode()).hexdigest()[:16]
        try:
            res = safe_svc.attach_with_idem_check(f"rec_{i}", key, fhash, fault)
            safe_outcomes[res["status"]] += 1
        except TimeoutError:
            rb = safe_svc.read_back(key)
            if rb["status"] == "PRESENT":
                if rb["file_hash"] == fhash:
                    safe_outcomes["REPLAY_ALREADY_COMMITTED"] += 1
                else:
                    safe_outcomes["KEY_CONFLICT"] += 1
            elif rb["status"] == "ABSENT":
                safe_svc.attach_with_idem_check(f"rec_{i}", key, fhash, "none")
                safe_outcomes["RETRY_AFTER_ABSENT_COMMITTED"] += 1
            else:
                safe_outcomes["HALT_ANOMALY"] += 1
        cnt = sum(1 for r in safe_svc.rows if r["idem_key"] == key)
        if cnt > 1:
            safe_dups += 1
        elif cnt == 0:
            safe_silent_drops += 1

    assert safe_dups == 0 and safe_silent_drops == 0

    return {
        "trials": n_trials,
        "seed": seed,
        "naive_blind_retry": {"duplicates": naive_dups, "dropped": naive_dropped},
        "read_back_first": {
            "duplicates": safe_dups,
            "silent_drops": safe_silent_drops,
            "outcomes": dict(sorted(safe_outcomes.items())),
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
