"""Data-query extension: one-to-many existence filter, keeping the parent grain."""
from dataclasses import replace
import json
from pathlib import Path
from knowledge_catalog import load_catalog
from graph_query import Graph, QueryService, GRANTS, fixture as base_fixture, client_order

def load_graph():
    return Graph(load_catalog(Path(__file__).with_name("query_graph_v3.json")))

def fixture():
    db = base_fixture()
    db.execute("PRAGMA query_only=OFF")
    db.executescript("""
    CREATE TABLE loan_notes (
      note_id INTEGER PRIMARY KEY,
      loan_id INTEGER NOT NULL REFERENCES loans(loan_id),
      note_kind TEXT NOT NULL
    );
    INSERT INTO loan_notes VALUES
      (1,1,'reminder'),(2,1,'reminder'),(3,2,'reminder'),
      (4,3,'inspection'),(5,4,'reminder'),(6,4,'reminder'),(7,6,'reminder');
    """)
    db.execute("PRAGMA query_only=ON")
    return db

EXTRA_FIELDS = frozenset({"field.loan_notes.loan_id", "field.loan_notes.note_kind"})
EXTRA_METRICS = frozenset({"metric.reminded_loan_count", "metric.reminded_returned_count"})
EXT_GRANTS = {
    **GRANTS,
    "analyst": replace(GRANTS["analyst"], fields=GRANTS["analyst"].fields | EXTRA_FIELDS,
                       metrics=GRANTS["analyst"].metrics | EXTRA_METRICS),
    "north_note_reader": replace(GRANTS["north_reader"],
        fields=GRANTS["north_reader"].fields | EXTRA_FIELDS,
        metrics=GRANTS["north_reader"].metrics | EXTRA_METRICS),
}

if __name__ == "__main__":
    graph, db = load_graph(), fixture()
    try:
        service = QueryService(db, graph, grants=EXT_GRANTS)
        examples = [
          ("X1", "analyst", "曾催还的借阅笔数", "总计"),
          ("X2", "analyst", "曾催还且归还的借阅笔数", "总计"),
          ("X3", "analyst", "曾催还且归还的借阅笔数", "类别"),
          ("X4", "north_note_reader", "曾催还的借阅笔数", "总计"),
          ("X5", "north_reader", "曾催还的借阅笔数", "总计"),
        ]
        for qid, actor, metric, dim in examples:
            req = {"metric_term": metric, "dimension_term": dim, "month": "2026-01"}
            print(json.dumps(service.query(qid, req, client_order(qid, req, graph), actor), ensure_ascii=False))
    finally:
        db.close()
