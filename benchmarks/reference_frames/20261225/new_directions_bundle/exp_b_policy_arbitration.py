"""Experiment B: Multi-contract conflict arbitration & order invariance.

Stdlib-only isolated synthetic prototype. Zero external dependencies.
"""
from dataclasses import dataclass
import itertools
import json


@dataclass(frozen=True)
class Policy:
    id: str
    require_predicates: frozenset
    forbid_predicates: frozenset
    forbid_edges: frozenset
    allow_cross_dept_detail: bool | None = None


def arbitrate(policies, target_edge):
    ordered = sorted(policies, key=lambda p: p.id)

    req_by_key = {}
    forbid_preds = {}
    cross_dept_votes = {"allow": [], "forbid": []}
    deny_edges = []

    for p in ordered:
        for pred in sorted(p.require_predicates):
            k, v = pred.split("=", 1)
            req_by_key.setdefault(k, {}).setdefault(v, []).append(p.id)
        for pred in sorted(p.forbid_predicates):
            forbid_preds.setdefault(pred, []).append(p.id)
        if target_edge in p.forbid_edges:
            deny_edges.append(p.id)
        if p.allow_cross_dept_detail is True:
            cross_dept_votes["allow"].append(p.id)
        elif p.allow_cross_dept_detail is False:
            cross_dept_votes["forbid"].append(p.id)

    conflicts = []

    for k, val_map in sorted(req_by_key.items()):
        if len(val_map) > 1:
            conflicts.append({
                "type": "CONTRADICTORY_VALUE",
                "key": k,
                "details": {v: sorted(pids) for v, pids in sorted(val_map.items())},
            })

    for k, val_map in sorted(req_by_key.items()):
        for v, req_pids in sorted(val_map.items()):
            pred = f"{k}={v}"
            if pred in forbid_preds:
                conflicts.append({
                    "type": "REQUIRE_AND_FORBID",
                    "predicate": pred,
                    "required_by": sorted(req_pids),
                    "forbidden_by": sorted(forbid_preds[pred]),
                })

    if cross_dept_votes["allow"] and cross_dept_votes["forbid"]:
        conflicts.append({
            "type": "SCOPE_FLAG_CONFLICT",
            "flag": "allow_cross_dept_detail",
            "allow": sorted(cross_dept_votes["allow"]),
            "forbid": sorted(cross_dept_votes["forbid"]),
        })

    if conflicts:
        return {"status": "POLICY_CONFLICT", "conflicts": conflicts}

    if deny_edges:
        return {"status": "EXPLICIT_CHAIN_PROHIBITION", "denied_by": sorted(deny_edges)}

    effective_reqs = sorted(f"{k}={next(iter(vm))}" for k, vm in req_by_key.items())
    return {
        "status": "READY",
        "effective_predicates": effective_reqs,
        "effective_forbids": sorted(forbid_preds.keys()),
    }


def run():
    p_stats = Policy("p1_statistics", frozenset({"active=1", "refund=0"}), frozenset(), frozenset())
    p_quality = Policy(
        "p2_quality_gate", frozenset({"active=1", "verified=1"}), frozenset(), frozenset(),
        allow_cross_dept_detail=False,
    )
    p_audit_conflict = Policy(
        "p2_audit_risk", frozenset({"refund=1"}), frozenset(), frozenset(),
        allow_cross_dept_detail=False,
    )
    p_forbid_active = Policy("p3_forbid_active", frozenset(), frozenset({"active=1"}), frozenset())
    p_deny_chain = Policy("p4_explicit_deny", frozenset(), frozenset(), frozenset({"edge:a0-b1-c2"}))

    compatible = arbitrate([p_stats, p_quality], "edge:a0-b1-c1")
    explicit_deny = arbitrate([p_stats, p_quality, p_deny_chain], "edge:a0-b1-c2")
    value_conflict = arbitrate([p_stats, p_audit_conflict], "edge:a0-b1-c1")
    req_forbid_conflict = arbitrate([p_stats, p_forbid_active], "edge:a0-b1-c1")

    all_four = [p_stats, p_audit_conflict, p_forbid_active, p_deny_chain]
    ref = arbitrate(all_four, "edge:a0-b1-c2")
    ref_sig = json.dumps(ref, sort_keys=True)
    perms = list(itertools.permutations(all_four))
    mismatches = sum(
        json.dumps(arbitrate(list(perm), "edge:a0-b1-c2"), sort_keys=True) != ref_sig
        for perm in perms
    )

    assert compatible["status"] == "READY"
    assert explicit_deny["status"] == "EXPLICIT_CHAIN_PROHIBITION"
    assert value_conflict["status"] == "POLICY_CONFLICT"
    assert req_forbid_conflict["status"] == "POLICY_CONFLICT"
    assert mismatches == 0 and ref["status"] == "POLICY_CONFLICT"

    return {
        "compatible": compatible,
        "explicit_deny": explicit_deny,
        "value_conflict": value_conflict,
        "require_forbid_conflict": req_forbid_conflict,
        "permutations_tested": len(perms),
        "permutation_mismatches": mismatches,
        "combined_conflict_and_deny_status": ref["status"],
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
