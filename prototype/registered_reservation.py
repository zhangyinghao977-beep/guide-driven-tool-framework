"""Run the original reservation example through registered guide/tool references."""
import json
import sqlite3
from pathlib import Path
from framework import MainGuide, Step
from graph_query import Graph
from reservation import ReservationSubGuide, Rules, DispatchTimeout

def load_reservation_graph():
    return Graph(json.loads(Path(__file__).with_name("reservation_guide.json").read_text(encoding="utf-8")))

def reservation_bindings(sub):
    def cleanup(c):
        sub.cleanup(c)
        return Step("done")
    return {
        "tool.reservation.prepare": sub.prepare,
        "tool.reservation.propose": sub.propose,
        "tool.reservation.inspect": sub.inspect,
        "tool.reservation.execute": sub.execute,
        "tool.reservation.receipt": sub.check_receipt,
        "tool.reservation.cleanup": cleanup,
    }

def run_registered(sub, graph, operation_id, request):
    return MainGuide(graph.build_guide("guide.reservation.main", reservation_bindings(sub),
        exception_bindings={"DispatchTimeout": DispatchTimeout})).run(operation_id, request)

if __name__ == "__main__":
    graph = load_reservation_graph()
    db = sqlite3.connect(":memory:")
    try:
        rules = Rules("v1", frozenset({"alice"}), frozenset({"09:00", "10:00"}))
        sub = ReservationSubGuide(rules, db)
        print(run_registered(sub, graph, "R1", {"actor":"alice","slot":"09:00"}))
        timeout = ReservationSubGuide(rules, db, fault="after_commit")
        print(run_registered(timeout, graph, "R2", {"actor":"alice","slot":"10:00"}))
        print("readback:", timeout.readback("R2","alice","10:00"))
    finally:
        db.close()
