"""Offline notice-to-Pool coordination test; reuse NoticeGraphRunner and patched DLC04 Pool.

No changes to public or original source. Independent cohorts; synthetic dispatcher and receipts.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sys
import time
from typing import Iterable

try:
    from dlc04.pool import Pool, Reading, Receipt
    from run_followup_tests import NoticeEvent, NoticeGraphRunner
except ImportError:  # Deferred until CLI main() injects --prototype-root / --review-root
    Pool = Reading = Receipt = NoticeEvent = NoticeGraphRunner = None  # type: ignore[assignment]


class DispatchFixture:
    """One meeting-scoped graph. Side effects selected only from the resolved head.

    Pending predecessor keeps existing obligations and never creates a new one.
    """

    def __init__(
        self,
        p: Pool,
        scope: str,
        *,
        projector_notices: Iterable[str] | None = None,
    ) -> None:
        self.p, self.scope = p, scope
        self.graph = NoticeGraphRunner()
        self.tokens: dict[str, str] = {}
        self.releases: dict[str, str] = {}
        self.dispatched: list[str] = []
        # Latest requested notice is not the last committed booking.
        self.committed_notice: str | None = None
        self.aborted: set[str] = set()
        self.messages: list[NoticeEvent] = []
        self.error_receipts: list[tuple[Receipt, str]] = []
        # Explicit opt-in set of notices requiring projector dispatch (avoids hardcoded "N1" exclusion).
        self.projector_notices: frozenset[str] = (
            frozenset(projector_notices)
            if projector_notices is not None
            else frozenset(("N2", "N3"))
        )
        self.res = {day: f"{scope}/{day}" for day in ("Tuesday", "Thursday")}
        for n, day in (("N2", "Thursday"), ("N3", "Tuesday")):
            if n in self.projector_notices:
                p.watch(self.chain(n), self.res[day])

    def chain(self, n: str) -> str:
        return f"{self.scope}/{n}"

    def slot(self, n: str) -> str:
        return self.res[self.graph.notices[n].day]

    def observe(self, slot: str, value: str = "free"):
        f = self.p.frame + 1
        return self.p.observe(Reading(self.p.run, slot, f, f"{slot}/read/{f}", value))

    def record_notice(self, ev: NoticeEvent):
        # Validate scope and payload immutability BEFORE recording into self.messages.
        if ev.meeting != self.scope:
            raise ValueError("wrong meeting")
        old = self.graph.notices.get(ev.notice_id)
        if old is not None and old != ev:
            raise ValueError("changed payload under same ID")
        self.messages.append(ev)
        self.graph.ingest(ev)
        return self.graph.current_state()

    def _retire(self, nid: str, *, release_granted: bool):
        if nid in self.releases:
            return
        tok = self.tokens[nid]
        slot = self.slot(nid)
        owner = self.p.owners.get(slot)
        if owner and owner["request"] == tok:
            if release_granted:
                self.releases[nid] = self.p.request_release(self.chain(nid), slot, tok)
        elif self.p.queue[slot].get(self.chain(nid)) == tok:
            self.p.withdraw(self.chain(nid), slot, tok)
            self.releases[nid] = "withdrawn"

    def reconcile_head(self):
        st = self.graph.current_state()
        if st["status"] != "resolved":
            return st
        head = st["current_notice"]
        if head in self.aborted:
            return st
        for nid in self.tokens:
            if nid != head:
                # Withdraw obsolete ungranted requests, but do NOT release
                # occupied resources while the replacement is unconfirmed.
                self._retire(nid, release_granted=False)
        if head in self.projector_notices and head not in self.tokens:
            self.tokens[head] = self.p.request(self.chain(head), self.slot(head))
            self.dispatched.append(head)
        return st

    def abort_current(self):
        """Explicit business cancellation of the uncommitted change, not its history."""
        st = self.graph.current_state()
        if st["status"] != "resolved" or st["current_notice"] == self.committed_notice:
            raise ValueError("No resolved uncommitted change to abort")
        self.aborted.add(st["current_notice"])
        for nid in self.tokens:
            if nid != self.committed_notice:
                self._retire(nid, release_granted=True)
        pending = any(nid != self.committed_notice and
                      self.p.owners.get(self.slot(nid), {}).get("request") == tok
                      for nid, tok in self.tokens.items())
        return {"status": "ROLLBACK_PENDING" if pending else "ROLLED_BACK",
                "committed_notice": self.committed_notice}

    def ingest(self, ev: NoticeEvent):
        self.record_notice(ev)
        return self.reconcile_head()

    def grant(self, n: str, value: str = "free"):
        slot = self.slot(n)
        self.observe(slot, value)
        return self.p.decide(slot)

    def receive(self, n: str, slot: str | None = None, token: str | None = None):
        slot = slot or self.slot(n)
        token = token or self.tokens[n]
        f = self.p.frame + 1
        e = Receipt(self.p.run, slot, f, f"{self.scope}/receipt/{n}/{f}", self.chain(n), token, "acquired", token)
        try:
            result = self.p.receipt(e)
        except ValueError as exc:
            self.error_receipts.append((e, str(exc)))
            return {"status": "unmatched"}
        if result["status"] == "acquired":
            st = self.graph.current_state()
            if (st["status"] != "resolved" or st["current_notice"] != n
                    or n in self.aborted or self.tokens.get(n) != token):
                # Physical evidence remains true even when business intent is obsolete.
                return {**result, "pool_status": "acquired", "status": "historical"}
            # Commit the replacement only after its bound acquisition receipt.
            self.committed_notice = n
            for nid in self.tokens:
                if nid != n:
                    self._retire(nid, release_granted=True)
        return result

    def release_ack(self, n: str):
        slot = self.slot(n)
        f = self.p.frame + 1
        t = self.tokens[n]
        op = self.releases[n]
        return self.p.release(Receipt(self.p.run, slot, f, f"{self.scope}/release/{n}/{f}", self.chain(n), t, "cancelled", op))

    def notices(self) -> dict[str, NoticeEvent]:
        return {
            n: NoticeEvent(n, pred, self.scope, day)
            for n, pred, day in (("N1", None, "Tuesday"), ("N2", "N1", "Thursday"), ("N3", "N2", "Tuesday"))
        }


def count_db(p: Pool) -> dict[str, int]:
    return {x: p.body.db.execute(f"select count(*) from {x}").fetchone()[0] for x in ("chain", "memory", "node")}


def run_group(kind: str, count: int, fixture_type=DispatchFixture) -> dict:
    start = time.perf_counter()
    out = {
        "cases": count,
        "passed": 0,
        "old_requests": 0,
        "new_requests": 0,
        "unmatched_C2": 0,
        "historical_C2": 0,
        "confirmed_C2": 0,
        "release_ack": 0,
        "withdrawn": 0,
        "independent_progress": 0,
        "committed_N3": 0,
        "retained_N2": 0,
        "aborted_N3": 0,
    }
    with closing(Pool(kind, handshake=True)) as p:
        for i in range(count):
            d = fixture_type(p, f"{kind}/{i}")
            n = d.notices()
            if kind == "missing_or_late_predecessor":
                # Enumerate the three orders where N3 is received before N2, not reshuffled afterwards.
                order = [("N1", "N3", "N2"), ("N3", "N1", "N2"), ("N3", "N2", "N1")][i % 3]
                for k, x in enumerate(order):
                    st = d.ingest(n[x])
                    if k < 2:
                        assert not d.tokens
                        if k == 1 and i % 2 == 0:
                            assert d.receive("N2", d.res["Thursday"], "unissued-C2")["status"] == "unmatched"
                            out["unmatched_C2"] += 1
                    if k == 0 and x == "N3":
                        assert st["status"] == "unresolved"
                assert st["current_notice"] == "N3" and d.dispatched == ["N3"]
                assert set(d.graph.notices) == {"N1", "N2", "N3"}
                assert d.grant("N3")["status"] == "granted"
                if i % 2 == 1:
                    assert d.receive("N2", d.res["Thursday"], "unissued-C2")["status"] == "unmatched"
                    out["unmatched_C2"] += 1
                assert d.res["Thursday"] not in p.owners and not p.queue[d.res["Thursday"]]
                assert d.receive("N3")["status"] == "acquired"
                # Duplicate old notice after all predecessors present cannot reschedule.
                d.ingest(n["N2"])
                assert d.dispatched == ["N3"]
            elif kind == "valid_then_replaced":
                for x in ("N1", "N2"):
                    d.ingest(n[x])
                assert d.grant("N2")["status"] == "granted"
                d.ingest(n["N3"])
                assert d.dispatched == ["N2", "N3"]
                assert "release_operation" not in p.owners[d.res["Thursday"]]
                assert d.committed_notice is None
                late = d.receive("N2")
                assert late["status"] == "historical" and late["pool_status"] == "acquired"
                assert d.committed_notice is None
                out["historical_C2"] += 1
                assert d.grant("N3")["status"] == "granted"
                assert d.receive("N3")["status"] == "acquired"
                # Only the confirmed replacement commits and initiates cleanup.
                assert d.committed_notice == "N3"
                assert "release_operation" in p.owners[d.res["Thursday"]]
                assert d.res["Thursday"] in p.owners
                assert d.release_ack("N2")["status"] == "cancelled"
                out["release_ack"] += 1
                assert d.res["Thursday"] not in p.owners
                assert d.res["Thursday"] in p.await_free
            elif kind == "valid_without_replacement":
                for x in (("N1", "N2") if i % 2 == 0 else ("N2", "N1")):
                    d.ingest(n[x])
                assert d.dispatched == ["N2"]
                assert d.grant("N2")["status"] == "granted"
                assert d.receive("N2")["status"] == "acquired"
                out["confirmed_C2"] += 1
                assert d.graph.current_state()["current_notice"] == "N2"
            elif kind == "queued_then_replaced":
                d.ingest(n["N1"])
                d.ingest(n["N2"])
                assert d.grant("N2", "busy")["status"] == "busy"
                t = d.tokens["N2"]
                d.ingest(n["N3"])
                assert t in p.withdrawn_requests and d.releases["N2"] == "withdrawn"
                out["withdrawn"] += 1
                d.observe(d.res["Thursday"])
                assert p.decide(d.res["Thursday"])["status"] == "idle"
                assert d.grant("N3")["status"] == "granted"
                assert d.receive("N3")["status"] == "acquired"
            elif kind in ("confirmed_then_commit", "confirmed_then_abort_busy",
                           "confirmed_then_abort_granted"):
                d.ingest(n["N1"])
                d.ingest(n["N2"])
                assert d.grant("N2")["status"] == "granted"
                assert d.receive("N2")["status"] == "acquired"
                assert d.committed_notice == "N2"
                d.ingest(n["N3"])
                assert d.graph.current_state()["current_notice"] == "N3"
                assert d.committed_notice == "N2"
                assert "release_operation" not in p.owners[d.res["Thursday"]]
                if kind == "confirmed_then_commit":
                    assert d.grant("N3")["status"] == "granted"
                    assert d.committed_notice == "N2" and "N2" not in d.releases
                    assert d.receive("N3")["status"] == "acquired"
                    assert d.committed_notice == "N3" and "N2" in d.releases
                    assert d.res["Thursday"] in p.owners
                    assert d.release_ack("N2")["status"] == "cancelled"
                    assert d.res["Thursday"] not in p.owners
                    out["release_ack"] += 1
                elif kind == "confirmed_then_abort_busy":
                    assert d.grant("N3", "busy")["status"] == "busy"
                    assert d.abort_current()["status"] == "ROLLED_BACK"
                    assert d.tokens["N3"] in p.withdrawn_requests
                    out["withdrawn"] += 1
                    d.observe(d.res["Tuesday"])
                    assert p.decide(d.res["Tuesday"])["status"] == "idle"
                    d.ingest(n["N3"])  # duplicate cannot restart the aborted change
                    assert d.dispatched == ["N2", "N3"] and d.committed_notice == "N2"
                    assert "release_operation" not in p.owners[d.res["Thursday"]]
                else:
                    assert d.grant("N3")["status"] == "granted"
                    assert d.abort_current()["status"] == "ROLLBACK_PENDING"
                    assert d.receive("N3")["status"] == "historical"
                    assert d.committed_notice == "N2"
                    assert d.res["Tuesday"] in p.owners
                    assert "release_operation" not in p.owners[d.res["Thursday"]]
                    assert d.release_ack("N3")["status"] == "cancelled"
                    assert d.abort_current()["status"] == "ROLLED_BACK"
                    assert d.committed_notice == "N2" and d.res["Thursday"] in p.owners
                    out["release_ack"] += 1
            elif kind == "independent_scope":
                d.ingest(n["N1"])
                d.ingest(n["N3"])
                assert d.graph.current_state()["status"] == "unresolved" and not d.tokens
                b = fixture_type(p, f"{d.scope}/other")
                m = b.notices()
                b.ingest(m["N1"])
                b.ingest(m["N2"])
                assert b.grant("N2")["status"] == "granted"
                assert b.receive("N2")["status"] == "acquired"
                out["independent_progress"] += 1
                # Conflicting event ID, plus cross-meeting predecessor attempt, rejected before append.
                before_len = len(d.messages)
                try:
                    d.ingest(NoticeEvent("N3", "N2", d.scope, "Thursday"))
                    raise AssertionError("changed ID accepted")
                except ValueError:
                    pass
                try:
                    d.ingest(m["N2"])
                    raise AssertionError("cross scope accepted")
                except ValueError:
                    pass
                assert len(d.messages) == before_len
                assert d.graph.current_state()["status"] == "unresolved" and not d.tokens
                d.ingest(n["N2"])
                assert d.dispatched == ["N3"] and p.owners[b.res["Thursday"]]["stage"] == "acquired"
                assert d.grant("N3")["status"] == "granted" and d.receive("N3")["status"] == "acquired"
            out["old_requests"] += ("N2" in d.tokens)
            out["new_requests"] += ("N3" in d.tokens)
            out["committed_N3"] += d.committed_notice == "N3"
            out["retained_N2"] += d.committed_notice == "N2" and d.res["Thursday"] in p.owners
            out["aborted_N3"] += "N3" in d.aborted
            out["passed"] += 1
        out["actual_sqlite_rows"] = count_db(p)
    out["seconds"] = round(time.perf_counter() - start, 3)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prototype-root", type=Path, required=True)
    parser.add_argument("--review-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--count", type=int, default=3000)
    args = parser.parse_args()

    # Allow standalone CLI invocation without forcing callers to mutate PYTHONPATH beforehand.
    global Pool, Reading, Receipt, NoticeEvent, NoticeGraphRunner
    for path in (str(args.prototype_root.resolve()), str(args.review_root.resolve())):
        if path not in sys.path:
            sys.path.insert(0, path)
    if Pool is None:
        from dlc04.pool import Pool as _Pool, Reading as _Reading, Receipt as _Receipt
        from run_followup_tests import NoticeEvent as _NoticeEvent, NoticeGraphRunner as _NoticeGraphRunner
        Pool, Reading, Receipt = _Pool, _Reading, _Receipt
        NoticeEvent, NoticeGraphRunner = _NoticeEvent, _NoticeGraphRunner

    result = {}
    for name in (
        "missing_or_late_predecessor",
        "valid_then_replaced",
        "valid_without_replacement",
        "queued_then_replaced",
        "independent_scope",
        "confirmed_then_commit",
        "confirmed_then_abort_busy",
        "confirmed_then_abort_granted",
    ):
        result[name] = run_group(name, args.count)
        print(name, json.dumps(result[name]), flush=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
