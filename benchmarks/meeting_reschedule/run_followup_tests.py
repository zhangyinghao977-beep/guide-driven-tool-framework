"""Supplementary offline verification tests for hongchenxian-prototype Issue #1:
1. Monika Dvorackova's out-of-order N2 predecessor test (#issuecomment-8131346854)
2. kimjooyoon / WTN C2 + Reversal side-by-side matrix (#issuecomment-8158690399)
3. Combined interaction test: out-of-order N3-before-N2 + delayed C2 for N2

Runs strictly offline against a temporary patched copy of DLC04/DLC05 (Bundle 01).
Zero hardcoded personal paths or private identifiers.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import random
import sqlite3
import sys
import time
from typing import Any


def _setup_imports(prototype_root: Path) -> None:
    root = str(prototype_root.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)


@dataclass(frozen=True)
class NoticeEvent:
    notice_id: str
    predecessor_id: str | None
    meeting: str
    day: str
    restricted: bool = False


@dataclass(frozen=True)
class ReceiptEvent:
    receipt_id: str
    meeting: str
    task: str
    notice_id: str
    day: str
    status: str = "acquired"


# ---------------------------------------------------------------------------
# 1A. Probe NATIVE Rebuilder behavior on out-of-order N3 before N2
# ---------------------------------------------------------------------------
def probe_native_rebuilder_ooo(Rebuilder) -> dict[str, Any]:
    with closing(sqlite3.connect(":memory:")) as db:
        rb = Rebuilder(db)
        _, anchors = rb.add_document(
            "Meeting: Tuesday 10:00.\n",
            "fixture:N1",
            [("time", 0, 23, ["meeting", "tuesday"])],
        )
        time_anchor = anchors["time"]

        # Attempt 1: Pass logical predecessor "N2" or fake patch ID 999 before N2 arrives
        ev_n3 = rb.body.remember("N3: Change back to Tuesday 10:00 (pred=N2)", "fixture:N3")
        stale_or_fk_error = None
        try:
            rb.append_patch(time_anchor, 999, "Meeting: Tuesday 10:00.", mode="update",
                            evidence=ev_n3, keywords=["meeting", "tuesday"])
        except Exception as exc:
            stale_or_fk_error = f"{type(exc).__name__}: {exc}"

        # Attempt 2: Append N3 first with head=None, then append late N2 with head=p_n3
        p_n3 = rb.append_patch(time_anchor, None, "Meeting: Tuesday 10:00.", mode="update",
                               evidence=ev_n3, keywords=["meeting", "tuesday"])
        ev_n2 = rb.body.remember("N2: Move to Thursday 10:00 (pred=N1)", "fixture:N2")
        p_n2 = rb.append_patch(time_anchor, p_n3, "Meeting: Thursday 10:00.", mode="update",
                               evidence=ev_n2, keywords=["meeting", "thursday"])
        shown = rb.show(time_anchor)
        return {
            "native_accepts_missing_predecessor_id": False,
            "error_when_referencing_missing_predecessor": stale_or_fk_error,
            "if_appended_in_arrival_order_current_fragment": shown["current_fragment"],
            "expected_logical_current_fragment": "Meeting: Tuesday 10:00.",
            "arrival_order_corrupts_to_thursday": shown["current_fragment"] == "Meeting: Thursday 10:00.",
            "patch_order_ids": [p_n3, p_n2],
        }


# ---------------------------------------------------------------------------
# 1B. Minimal layered runner: predecessor placeholder + dependency map + wake
# ---------------------------------------------------------------------------
class NoticeGraphRunner:
    """Minimal external coordination layer over an immutable raw-event table.
    - Never discards out-of-order notices.
    - Inserts explicit placeholder state when predecessor_id is unknown.
    - Recomputes resolved chain deterministically on arrival (wake-on-arrival).
    - Preserves explicit unresolved status under role-filtered views.
    """

    def __init__(self) -> None:
        self.raw_events: list[NoticeEvent] = []
        self.notices: dict[str, NoticeEvent] = {}
        self.waiting_on: dict[str, set[str]] = {}  # pred_id -> {child_notice_id}
        self.unresolved_children: dict[str, str] = {}  # child_id -> missing_pred_id
        self.resolved: set[str] = set()
        self.wake_count: int = 0
        self.duplicate_count: int = 0

    def ingest(self, ev: NoticeEvent) -> None:
        self.raw_events.append(ev)
        if ev.notice_id in self.notices:
            self.duplicate_count += 1
            return
        self.notices[ev.notice_id] = ev

        if ev.predecessor_id is None or ev.predecessor_id in self.resolved:
            self._resolve_and_wake(ev.notice_id)
        else:
            # Explicit predecessor placeholder + dependency registration
            self.waiting_on.setdefault(ev.predecessor_id, set()).add(ev.notice_id)
            self.unresolved_children[ev.notice_id] = ev.predecessor_id

    def _resolve_and_wake(self, notice_id: str) -> None:
        stack = [notice_id]
        while stack:
            nid = stack.pop()
            if nid in self.resolved:
                continue
            self.resolved.add(nid)
            self.unresolved_children.pop(nid, None)
            children = self.waiting_on.pop(nid, set())
            for cid in sorted(children):
                self.wake_count += 1
                stack.append(cid)

    def current_state(self, *, audience: str = "admin") -> dict[str, Any]:
        # Build successor map strictly over resolved notices
        has_successor: set[str] = set()
        for nid in self.resolved:
            pred = self.notices[nid].predecessor_id
            if pred is not None:
                has_successor.add(pred)

        resolved_heads = sorted(nid for nid in self.resolved if nid not in has_successor)
        pending = sorted(self.unresolved_children.keys())

        if pending:
            # Explicit unresolved state: never silently promote a disconnected N3 as current
            current = None
            status = "unresolved"
        elif len(resolved_heads) == 1:
            current = resolved_heads[0]
            status = "resolved"
        elif len(resolved_heads) == 0:
            current = None
            status = "empty"
        else:
            current = None
            status = "conflict"

        # Role-filtered view: hide restricted notice bodies, preserve explicit unresolved/restricted signal
        if audience != "admin":
            visible_resolved = sorted(
                nid for nid in self.resolved if not self.notices[nid].restricted
            )
            hidden_count = sum(
                1 for nid, ev in self.notices.items() if ev.restricted
            )
            if status == "unresolved":
                return {
                    "audience": audience,
                    "status": "unresolved",
                    "current_notice": None,
                    "visible_resolved_ids": visible_resolved,
                    "hidden_notice_count": hidden_count,
                    "pending_ids_redacted": len(pending),
                }
            if current is not None and self.notices[current].restricted:
                return {
                    "audience": audience,
                    "status": "restricted_current",
                    "current_notice": None,
                    "visible_resolved_ids": visible_resolved,
                    "hidden_notice_count": hidden_count,
                    "pending_ids_redacted": 0,
                }
            return {
                "audience": audience,
                "status": status,
                "current_notice": current,
                "visible_resolved_ids": visible_resolved,
                "hidden_notice_count": hidden_count,
                "pending_ids_redacted": 0,
            }

        return {
            "audience": audience,
            "status": status,
            "current_notice": current,
            "historical_ids": sorted(self.resolved - ({current} if current else set())),
            "pending_ids": pending,
            "missing_predecessors": sorted(set(self.unresolved_children.values())),
            "wake_count": self.wake_count,
            "duplicate_count": self.duplicate_count,
        }


def run_monika_tests(Rebuilder) -> dict[str, Any]:
    native_probe = probe_native_rebuilder_ooo(Rebuilder)

    n1 = NoticeEvent("N1", None, "weekly", "Tuesday", restricted=False)
    n2 = NoticeEvent("N2", "N1", "weekly", "Thursday", restricted=True)
    n3 = NoticeEvent("N3", "N2", "weekly", "Tuesday", restricted=False)

    # Core scenario: N1 -> N3 (before N2) -> N2 arrives later
    r = NoticeGraphRunner()
    r.ingest(n1)
    r.ingest(n3)
    mid = r.current_state()
    mid_team = r.current_state(audience="team")
    r.ingest(n2)
    final = r.current_state()
    final_team = r.current_state(audience="team")

    # Negative control (a): N2 never arrives
    nc_missing = NoticeGraphRunner()
    nc_missing.ingest(n1)
    nc_missing.ingest(n3)
    nc_a = nc_missing.current_state()

    # Negative control (b): wrong/unknown predecessor ID
    nc_wrong = NoticeGraphRunner()
    nc_wrong.ingest(n1)
    nc_wrong.ingest(n2)
    nc_wrong.ingest(NoticeEvent("N3", "N999", "weekly", "Tuesday"))
    nc_b = nc_wrong.current_state()

    # Negative control (c): duplicate replay of N3 + late N1 arriving out of order
    nc_dup = NoticeGraphRunner()
    nc_dup.ingest(n3)
    nc_dup.ingest(n3)  # dup
    nc_dup.ingest(n2)
    nc_dup.ingest(n1)  # late N1
    nc_dup.ingest(n3)  # dup after resolve
    nc_c = nc_dup.current_state()

    # Negative control (d): role-filtered projection hides restricted N2 while preserving unresolved
    nc_d_pass = (
        mid_team["status"] == "unresolved"
        and mid_team["current_notice"] is None
        and mid_team["hidden_notice_count"] == 0  # N2 hasn't arrived yet
        and final_team["current_notice"] == "N3"
        and "N2" not in final_team["visible_resolved_ids"]
        and final_team["hidden_notice_count"] == 1
    )

    # Also test restricted current head (only N1 and restricted N2 arrived)
    nc_res = NoticeGraphRunner()
    nc_res.ingest(n1)
    nc_res.ingest(n2)
    nc_res_team = nc_res.current_state(audience="team")

    # Scale check: 3,000 synthetic out-of-order schedules
    rng = random.Random(20261229)
    premature_acceptances = 0
    converged = 0
    total_duplicates = 0
    t0 = time.perf_counter()
    for i in range(3000):
        length = rng.randint(3, 6)
        chain = [
            NoticeEvent(f"N{k}", None if k == 1 else f"N{k-1}", f"m{i}", f"slot{k}")
            for k in range(1, length + 1)
        ]
        target = chain[-1].notice_id
        # Force an out-of-order permutation where the last notice precedes its predecessor
        perm = chain[:]
        while True:
            rng.shuffle(perm)
            idx_last = next(j for j, e in enumerate(perm) if e.notice_id == target)
            idx_prev = next(j for j, e in enumerate(perm) if e.notice_id == chain[-2].notice_id)
            if idx_last < idx_prev:
                break
        # Inject 0..2 random duplicates
        extras = [rng.choice(chain) for _ in range(rng.randint(0, 2))]
        total_duplicates += len(extras)
        stream = perm + extras
        rng.shuffle(stream)

        runner = NoticeGraphRunner()
        seen_all_prefix = set()
        for ev in stream:
            runner.ingest(ev)
            seen_all_prefix.add(ev.notice_id)
            st = runner.current_state()
            # Invariant: target must NEVER be accepted as current while any predecessor is missing
            if st["current_notice"] == target and len(seen_all_prefix) < length:
                premature_acceptances += 1

        final_st = runner.current_state()
        if final_st["status"] == "resolved" and final_st["current_notice"] == target:
            converged += 1
    scale_wall_s = round(time.perf_counter() - t0, 3)

    return {
        "native_rebuilder_probe": native_probe,
        "layered_runner_core": {
            "mid_after_N1_N3": mid,
            "mid_team_view": mid_team,
            "final_after_N2_arrives": final,
            "final_team_view": final_team,
        },
        "negative_controls": {
            "a_N2_never_arrives": {
                "status": nc_a["status"],
                "current_notice": nc_a["current_notice"],
                "pending_ids": nc_a["pending_ids"],
                "pass": nc_a["status"] == "unresolved" and nc_a["current_notice"] is None,
            },
            "b_wrong_predecessor_N999": {
                "status": nc_b["status"],
                "current_notice": nc_b["current_notice"],
                "missing_predecessors": nc_b["missing_predecessors"],
                "pass": nc_b["status"] == "unresolved" and nc_b["current_notice"] is None,
            },
            "c_dup_N3_and_late_N1": {
                "status": nc_c["status"],
                "current_notice": nc_c["current_notice"],
                "duplicate_count": nc_c["duplicate_count"],
                "historical_ids": nc_c["historical_ids"],
                "pass": (
                    nc_c["status"] == "resolved"
                    and nc_c["current_notice"] == "N3"
                    and nc_c["duplicate_count"] == 2
                    and nc_c["historical_ids"] == ["N1", "N2"]
                ),
            },
            "d_role_filtered_projection": {
                "mid_team_status": mid_team["status"],
                "final_team_visible_resolved": final_team["visible_resolved_ids"],
                "final_team_hidden_count": final_team["hidden_notice_count"],
                "restricted_head_team_status": nc_res_team["status"],
                "restricted_head_current_notice": nc_res_team["current_notice"],
                "pass": nc_d_pass and nc_res_team["status"] == "restricted_current" and nc_res_team["current_notice"] is None,
            },
        },
        "scale_cohort": {
            "schedules": 3000,
            "injected_duplicates": total_duplicates,
            "premature_acceptances": premature_acceptances,
            "converged": converged,
            "passed": premature_acceptances == 0 and converged == 3000,
            "wall_s": scale_wall_s,
        },
    }


# ---------------------------------------------------------------------------
# 2. kimjooyoon / WTN C2 + Reversal side-by-side matrix (+ Bundle 01 Pool)
# ---------------------------------------------------------------------------
def eval_projector_status(
    current_notice_id: str | None,
    meeting: str,
    task: str,
    receipts: list[ReceiptEvent],
    *,
    strict_notice_binding: bool,
) -> str:
    if current_notice_id is None:
        return "open"
    for r in receipts:
        if r.meeting == meeting and r.task == task:
            if not strict_notice_binding:
                return "confirmed"
            if r.notice_id == current_notice_id:
                return "confirmed"
    return "open"


def run_wtn_pool_check(Pool, Reading, Receipt, schedule_name: str, notices: list[NoticeEvent],
                       c2_for_n2: ReceiptEvent, follow_up_c3: ReceiptEvent | None = None) -> dict[str, Any]:
    """Run the exact patched Bundle 01 Pool(handshake=True) on the N1/N2/N3/H1/C2 sequence.
    Each notice's target day corresponds to a separate projector slot (e.g., projector:Thursday vs projector:Tuesday).
    """
    with closing(Pool(f"wtn-{schedule_name}", handshake=True)) as pool:
        runner = NoticeGraphRunner()
        slot_tokens: dict[str, str] = {}
        active_chain: dict[str, str] = {}

        # Register independent slots for Tuesday & Thursday
        for day in ("Tuesday", "Thursday"):
            slot = f"projector:{day}"
            for ch in ("N1", "N2", "N3"):
                pool.watch(ch, slot)
            pool.observe(Reading(pool.run, slot, 1, f"{slot}/free/1", "free"))

        # Replay notices
        frame = 2
        for n in notices:
            runner.ingest(n)
            if n.notice_id == "N2":
                # Reserve Thursday projector for N2, do NOT acquire yet (C2 arrives later)
                tok = pool.request("N2", "projector:Thursday")
                dec = pool.decide("projector:Thursday")
                assert dec["request"] == tok
                slot_tokens["N2"] = tok
                active_chain["N2"] = "projector:Thursday"
            elif n.notice_id == "N3":
                # Reversal moves active meeting back to Tuesday; release N2's Thursday reservation if held
                if "N2" in slot_tokens:
                    pool.request_release("N2", "projector:Thursday", slot_tokens["N2"])
                tok = pool.request("N3", "projector:Tuesday")
                dec = pool.decide("projector:Tuesday")
                assert dec["request"] == tok
                slot_tokens["N3"] = tok
                active_chain["N3"] = "projector:Tuesday"
            frame += 1

        st = runner.current_state()
        current_nid = st["current_notice"]

        # Append delayed C2 (confirms projector for N2 / Thursday only)
        # Bundle 01 strictly enforces operation == request token for 'acquired' receipts
        c2_res = pool.receipt(Receipt(
            pool.run, "projector:Thursday", frame, f"rcpt/{c2_for_n2.receipt_id}",
            "N2", slot_tokens["N2"], "acquired", slot_tokens["N2"],
        ))
        frame += 1

        # Pool-level confirmation check for the *current* notice's slot
        current_slot = f"projector:{runner.notices[current_nid].day}" if current_nid else None
        current_owner = pool.owners.get(current_slot) if current_slot else None
        pool_current_status = (
            "confirmed" if (current_owner and current_owner["chain"] == current_nid and current_owner["stage"] == "acquired")
            else "open"
        )

        # Verify optional fresh C3 confirmation bound to N3 closes Tuesday cleanly
        after_c3 = None
        if follow_up_c3 and "N3" in slot_tokens:
            c3_res = pool.receipt(Receipt(
                pool.run, "projector:Tuesday", frame, f"rcpt/{follow_up_c3.receipt_id}",
                "N3", slot_tokens["N3"], "acquired", slot_tokens["N3"],
            ))
            owner_tue = pool.owners.get("projector:Tuesday")
            after_c3 = {
                "c3_receipt_result": c3_res["status"],
                "current_status": "confirmed" if (owner_tue and owner_tue["chain"] == "N3" and owner_tue["stage"] == "acquired") else "open",
            }

        return {
            "current_notice": current_nid,
            "c2_pool_result": c2_res["status"],
            "pool_current_status_after_C2": pool_current_status,
            "after_fresh_C3_for_N3": after_c3,
        }


def run_wtn_matrix(Pool, Reading, Receipt) -> dict[str, Any]:
    n1 = NoticeEvent("N1", None, "weekly", "Tuesday")
    n2 = NoticeEvent("N2", "N1", "weekly", "Thursday")
    n3 = NoticeEvent("N3", "N2", "weekly", "Tuesday")
    c2 = ReceiptEvent("C2", "weekly", "projector", "N2", "Thursday")
    c3 = ReceiptEvent("C3", "weekly", "projector", "N3", "Tuesday")

    schedules = [
        ("In order", [n1, n2]),
        ("Late N1", [n2, n1]),
        ("Reversal", [n1, n2, n3]),
    ]

    rows = []
    for name, seq in schedules:
        runner = NoticeGraphRunner()
        for ev in seq:
            runner.ingest(ev)
        st = runner.current_state()
        current_nid = st["current_notice"]
        before_c2 = eval_projector_status(current_nid, "weekly", "projector", [], strict_notice_binding=True)
        any_receipt = eval_projector_status(current_nid, "weekly", "projector", [c2], strict_notice_binding=False)
        strict_receipt = eval_projector_status(current_nid, "weekly", "projector", [c2], strict_notice_binding=True)
        pool_check = run_wtn_pool_check(Pool, Reading, Receipt, name.replace(" ", "_"), seq, c2, c3 if name == "Reversal" else None)

        rows.append({
            "schedule": name,
            "current_citation": current_nid,
            "n1_is_historical": "N1" in st["historical_ids"],
            "before_c2": before_c2,
            "any_projector_receipt": any_receipt,
            "receipt_for_current_notice": strict_receipt,
            "bundle01_pool": pool_check,
        })

    expected_pass = (
        rows[0]["current_citation"] == "N2" and rows[0]["any_projector_receipt"] == "confirmed" and rows[0]["receipt_for_current_notice"] == "confirmed"
        and rows[1]["current_citation"] == "N2" and rows[1]["any_projector_receipt"] == "confirmed" and rows[1]["receipt_for_current_notice"] == "confirmed"
        and rows[2]["current_citation"] == "N3" and rows[2]["any_projector_receipt"] == "confirmed" and rows[2]["receipt_for_current_notice"] == "open"
        and rows[2]["bundle01_pool"]["c2_pool_result"] == "historical"
        and rows[2]["bundle01_pool"]["pool_current_status_after_C2"] == "open"
        and rows[2]["bundle01_pool"]["after_fresh_C3_for_N3"]["current_status"] == "confirmed"
        and all(r["n1_is_historical"] for r in rows)
    )
    return {"matrix": rows, "all_expected_invariants_passed": expected_pass}


# ---------------------------------------------------------------------------
# 3. Combined test: Out-of-order (N3 before N2) + Delayed C2 for N2
# ---------------------------------------------------------------------------
def run_combined_test() -> dict[str, Any]:
    n1 = NoticeEvent("N1", None, "weekly", "Tuesday")
    n2 = NoticeEvent("N2", "N1", "weekly", "Thursday")
    n3 = NoticeEvent("N3", "N2", "weekly", "Tuesday")
    c2 = ReceiptEvent("C2", "weekly", "projector", "N2", "Thursday")

    scenarios = {
        "C2_arrives_while_N3_pending": [n1, n3, ("RECEIPT", c2), n2],
        "N2_wakes_N3_then_C2_arrives": [n1, n3, n2, ("RECEIPT", c2)],
    }

    results = {}
    for name, stream in scenarios.items():
        runner = NoticeGraphRunner()
        receipts: list[ReceiptEvent] = []
        trace = []
        for item in stream:
            if isinstance(item, tuple) and item[0] == "RECEIPT":
                receipts.append(item[1])
                label = item[1].receipt_id
            else:
                runner.ingest(item)
                label = item.notice_id

            st = runner.current_state()
            # Naive rule: takes latest resolved notice ID even when pending exists + any receipt
            resolved_only_head = max(runner.resolved) if runner.resolved else None
            naive_status = eval_projector_status(resolved_only_head, "weekly", "projector", receipts, strict_notice_binding=False)
            # Strict rule: respects unresolved state AND receipt.notice_id == current_notice
            strict_status = eval_projector_status(st["current_notice"], "weekly", "projector", receipts, strict_notice_binding=True)

            trace.append({
                "after_event": label,
                "status": st["status"],
                "current_notice": st["current_notice"],
                "pending_ids": st["pending_ids"],
                "naive_projector_status": naive_status,
                "strict_projector_status": strict_status,
            })

        results[name] = {
            "trace": trace,
            "naive_false_confirmed_steps": [t["after_event"] for t in trace if t["naive_projector_status"] == "confirmed"],
            "strict_ever_falsely_confirmed": any(t["strict_projector_status"] == "confirmed" for t in trace),
        }

    # Subtle interaction check: when C2 arrives BEFORE N2, naive rule falsely confirms
    # as soon as C2 arrives (on N1/N3 unresolved state) AND stays falsely confirmed after N2 wakes N3!
    return {
        "scenarios": results,
        "subtle_interaction_caught": (
            len(results["C2_arrives_while_N3_pending"]["naive_false_confirmed_steps"]) > 0
            and not results["C2_arrives_while_N3_pending"]["strict_ever_falsely_confirmed"]
            and not results["N2_wakes_N3_then_C2_arrives"]["strict_ever_falsely_confirmed"]
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prototype-root", type=Path, required=True,
                        help="Path to extracted DLC04/DLC05 prototype patched with Bundle 01 resource_handshake.patch")
    parser.add_argument("--out", type=Path, default=Path("recorded_results.json"))
    args = parser.parse_args()

    _setup_imports(args.prototype_root)
    from dlc01.rebuild import Rebuilder
    from dlc04.pool import Pool, Reading, Receipt

    output = {
        "monika_out_of_order_N2": run_monika_tests(Rebuilder),
        "kimjooyoon_wtn_C2_reversal": run_wtn_matrix(Pool, Reading, Receipt),
        "combined_N3_before_N2_plus_C2": run_combined_test(),
        "boundaries": [
            "strictly offline synthetic reproduction; no network, LLM, or external booking service",
            "NoticeGraphRunner is a minimal layered harness over immutable raw events, not a merge into public repo",
            "role-filtered test checks audience visibility and explicit unresolved state without mutating raw history",
        ],
    }

    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "monika_native_corrupts_to_thursday": output["monika_out_of_order_N2"]["native_rebuilder_probe"]["arrival_order_corrupts_to_thursday"],
        "monika_negative_controls": {k: v["pass"] for k, v in output["monika_out_of_order_N2"]["negative_controls"].items()},
        "monika_scale": output["monika_out_of_order_N2"]["scale_cohort"],
        "wtn_all_passed": output["kimjooyoon_wtn_C2_reversal"]["all_expected_invariants_passed"],
        "combined_interaction_caught": output["combined_N3_before_N2_plus_C2"]["subtle_interaction_caught"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
