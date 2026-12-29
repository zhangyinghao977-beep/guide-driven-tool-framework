"""Registered Guide bridge for the relocated synthetic meeting evidence.
The Pool is an optional pinned external implementation; no second framework.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from uuid import uuid4

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resource-root", type=Path, required=True, help="Pinned Hongchenxian repository checkout")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--count", type=int, default=3000)
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here.parents[1]/"prototype"), str(args.resource_root.resolve()), str(here)]
    from framework import MainGuide, Step
    from knowledge_graph import Graph
    from run_followup_tests import NoticeEvent
    from dispatch_valid_head_probe import DispatchFixture, run_group

    graph = Graph(json.loads((here/"meeting_guide.json").read_text(encoding="utf-8")))
    class GuideFixture(DispatchFixture):
        counters = {}
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.last_receipt = None
            self.guide = MainGuide(graph.build_guide("guide.meeting.main", {
                "tool.meeting.record": self.record,
                "tool.meeting.reconcile": self.schedule,
            }))

        def record(self, c):
            try:
                st = self.record_notice(NoticeEvent(**c["request"]))
            except (ValueError, TypeError):
                return Step("deny")
            if st["status"] == "resolved":
                return Step("resolved", {"head": st["current_notice"]})
            return Step("pending" if st["status"] == "unresolved" else "conflict")

        def schedule(self, c):
            st = self.graph.current_state()
            if st["status"] != "resolved" or st["current_notice"] != c["head"]:
                return Step("stale")
            self.reconcile_head()
            # This establishes intent, not completed business booking.
            return Step("scheduled")

        def ingest(self, ev):
            before = len(self.dispatched)
            self.last_receipt = r = self.guide.run(uuid4().hex, asdict(ev))
            self.counters[r.status] = self.counters.get(r.status, 0) + 1
            if r.status in ("WAITING_PREDECESSOR","CONFLICT","DENIED"):
                assert all(node != "reconcile" for node, _ in r.trace)
                assert len(self.dispatched) == before
            if r.status == "DENIED":
                raise ValueError("notice rejected by Guide")
            assert r.status in ("WAITING_PREDECESSOR","CONFLICT","RESOURCE_REQUESTS_RECONCILED"), r
            return self.graph.current_state()

    results = {}
    for name in ("missing_or_late_predecessor","valid_then_replaced","valid_without_replacement",
                 "queued_then_replaced","independent_scope",
                 "confirmed_then_commit","confirmed_then_abort_busy","confirmed_then_abort_granted"):
        GuideFixture.counters = {}
        results[name] = run_group(name, args.count, fixture_type=GuideFixture)
        results[name]["guide_receipts"] = dict(GuideFixture.counters)
        print(name, json.dumps(results[name]), flush=True)
    args.out.write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
