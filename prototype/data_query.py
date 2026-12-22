"""Fictional read-only query service, using the registered knowledge and guide."""
import json
from dataclasses import dataclass, asdict
from datetime import date
from pathlib import Path
import sqlite3
from framework import Guide, MainGuide, Node, Step

def load_knowledge():
    return json.loads(Path(__file__).with_name("query_knowledge.json").read_text(encoding="utf-8"))

def prepare(request, knowledge):
    """Shared symbolic preparation: identifiers refer to public toy definitions."""
    index = knowledge["symbol_index"]
    return {kind: tuple(index[kind].get(request.get(kind + "_term", ""), []))
            for kind in ("metric", "dimension")}

def inspect(request, candidates, knowledge):
    """Shared work-order validation. No selection is inferred from rank."""
    chosen = {}
    for kind, candidates_for_kind in candidates.items():
        selected = request.get(kind + "_choice")
        if selected is None and len(candidates_for_kind) == 1:
            selected = candidates_for_kind[0]
        if selected not in candidates_for_kind:
            return None
        chosen[kind] = selected
    month = request.get("month")
    try:
        if month != date.fromisoformat(month + "-01").strftime("%Y-%m"):
            return None
    except (TypeError, ValueError):
        return None
    sub = knowledge["sub_guide"]
    if (chosen["metric"] not in sub["allowed_metrics"] or
            chosen["dimension"] not in sub["allowed_dimensions"]):
        return None
    dim = knowledge["dimensions"][chosen["dimension"]]
    return {"version": knowledge["release"], "guide": sub["id"],
            "metric": chosen["metric"], "dimension": chosen["dimension"],
            "relationship": dim["relationship"], "month": month}

def client_work_order(question_id, request, knowledge):
    order = inspect(request, prepare(request, knowledge), knowledge)
    return None if order is None else {"question_id": question_id, **order}

@dataclass(frozen=True)
class Grant:
    fields: frozenset[str]
    branches: tuple[str, ...]
    allow_metrics: frozenset[str]
    allow_dimensions: frozenset[str]
    forbidden: frozenset[str] = frozenset()
    required: frozenset[str] = frozenset()

FULL = frozenset({"loans.loan_id", "loans.book_id", "loans.branch", "loans.month",
                  "books.book_id", "books.category"})
GRANTS = {
    "north_reader": Grant(FULL - {"books.book_id", "books.category"}, ("North",),
                          frozenset({"loan_count", "distinct_books"}), frozenset({"branch", "total"}),
                          forbidden=frozenset({"loans.member_id"}), required=frozenset({"loans.branch"})),
    "analyst": Grant(FULL, ("North", "South"), frozenset({"loan_count", "distinct_books"}),
                      frozenset({"branch", "category", "total"}), forbidden=frozenset({"loans.member_id"}),
                      required=frozenset({"loans.branch"})),
}

def access_check(order, grant, knowledge):
    if grant is None or not grant.branches:
        return False
    if order["metric"] not in grant.allow_metrics or order["dimension"] not in grant.allow_dimensions:
        return False
    metric = knowledge["metrics"][order["metric"]]
    dim = knowledge["dimensions"][order["dimension"]]
    # The toy compiler's actual field uses must agree with registered definitions.
    # This is a closed plan check, not a general SQL parser.
    metric_fields = {"count_rows": {"loans.loan_id"},
                     "count_distinct_books": {"loans.book_id"}}.get(metric["aggregate"])
    dim_fields = {"branch": {"loans.branch"}, "total": set(),
                  "category": {"loans.book_id", "books.book_id", "books.category"}}.get(order["dimension"])
    if metric_fields is None or dim_fields is None:
        return False
    if (metric_fields != set(metric["required_fields"]) or
            dim_fields != set(dim["required_fields"]) or
            set(knowledge["sub_guide"]["required_filters"]) != {"loans.month", "loans.branch"} or
            dim["relationship"] != ("loan_book" if order["dimension"] == "category" else None)):
        return False
    if dim["relationship"] and dim["relationship"] not in knowledge["sub_guide"]["allowed_relationships"]:
        return False
    fields = metric_fields | dim_fields | {"loans.month", "loans.branch"}
    return (fields <= grant.fields and not fields & grant.forbidden and
            grant.required <= fields)

def canonical_plan(order):
    return {key: order[key] for key in ("metric", "dimension", "relationship", "month")}

def compile_sql(plan, grant, knowledge):
    """Closed structured plan compiler; intentionally does not parse arbitrary SQL."""
    metric = {"count_rows": "COUNT(l.loan_id)", "count_distinct_books": "COUNT(DISTINCT l.book_id)"}[knowledge["metrics"][plan["metric"]]["aggregate"]]
    dim = {"branch": "l.branch", "category": "b.category", "total": None}[plan["dimension"]]
    join = ""
    if plan["relationship"] == "loan_book":
        if knowledge["relationships"]["loan_book"] != {
                "from": "loans.book_id", "to": "books.book_id", "cardinality": "many-to-one",
                "join": "inner", "condition": "book_id equality"}:
            raise ValueError("unsupported relationship definition")
        join = " JOIN books b ON l.book_id = b.book_id"
    marks = ",".join("?" for _ in grant.branches)
    projection = f"{dim} AS group_key, {metric} AS value" if dim else f"{metric} AS value"
    group = f" GROUP BY {dim} ORDER BY {dim}" if dim else ""
    return (f"SELECT {projection} FROM loans l{join} WHERE l.month = ? AND l.branch IN ({marks}){group}",
            (plan["month"], *grant.branches))

def fixture():
    db = sqlite3.connect(":memory:")
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE books (
      book_id INTEGER PRIMARY KEY, category TEXT NOT NULL, title TEXT NOT NULL
    );
    CREATE TABLE loans (
      loan_id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(book_id),
      branch TEXT NOT NULL, month TEXT NOT NULL, member_id TEXT NOT NULL
    );
    INSERT INTO books VALUES (1,'Fiction','Paper Boat'),(2,'Science','Stars'),(3,'Fiction','Wind');
    INSERT INTO loans VALUES
      (1,1,'North','2026-01','fixture-a'),(2,1,'North','2026-01','fixture-b'),
      (3,2,'North','2026-01','fixture-c'),(4,3,'South','2026-01','fixture-d'),
      (5,2,'South','2026-01','fixture-e'),(6,2,'South','2026-02','fixture-f');
    """)
    db.execute("PRAGMA query_only=ON")
    return db

class QueryService:
    def __init__(self, db, knowledge, grants=None, planner=None):
        self.db, self.knowledge = db, knowledge
        self.grants = GRANTS if grants is None else grants
        self.planner = canonical_plan if planner is None else planner
        self.audit = []

    def query(self, *, question_id, request, work_order, actor):
        # Actor is treated as authenticated context for this toy, not a field in the model plan.
        # Real authentication remains outside this example.
        grant = self.grants.get(actor)
        result = {}
        registered = self.knowledge["main_guide"]
        def prepare_node(c):
            return Step("ready", {"candidates": prepare(c["request"], self.knowledge)})
        def inspect_node(c):
            rebuilt = inspect(c["request"], c["candidates"], self.knowledge)
            if rebuilt is None:
                return Step("clarify")
            expected = {"question_id": c["operation_id"], **rebuilt}
            if work_order != expected:
                return Step("reject")
            return Step("accepted", {"order": rebuilt})
        def check_access_node(c):
            return Step("allowed" if access_check(c["order"], grant, self.knowledge) else "denied")
        def plan_node(c):
            # Pass only the confirmed structured request; planner cannot grant permissions.
            return Step("proposed", {"plan": self.planner(dict(c["order"]))})
        def verify_node(c):
            if (c["plan"] != canonical_plan(c["order"]) or
                    not access_check(c["order"], grant, self.knowledge)):
                return Step("denied")
            return Step("verified")
        def execute_node(c):
            sql, params = compile_sql(c["plan"], grant, self.knowledge)
            result["sql"] = sql
            cursor = self.db.execute(sql, params)
            columns = [x[0] for x in cursor.description]
            result["rows"] = [dict(zip(columns, row)) for row in cursor.fetchall()]
            return Step("done")
        bindings = {"prepare": prepare_node, "inspect": inspect_node, "check_access": check_access_node,
                    "plan": plan_node, "verify_plan": verify_node, "execute": execute_node}
        allowed_exceptions = {"OperationalError": sqlite3.OperationalError}
        nodes = {name: Node(bindings[name], paths,
                     {allowed_exceptions[e]: o for e, o in registered["exceptions"].get(name, {}).items()})
                 for name, paths in registered["nodes"].items()}
        guide = Guide(registered["start"], nodes,
                      {key: tuple(value) for key, value in registered["terminals"].items()})
        receipt = MainGuide(guide).run(question_id, request)
        # Internal audit only: no response rows or bound parameter values.
        self.audit.append({"question_id": question_id, "version": self.knowledge["release"],
                           "decision": receipt.status, "sql": result.get("sql"),
                           "trace": receipt.trace})
        public = {"question_id": question_id, "status": receipt.status,
                  "next_action": receipt.next_action}
        if receipt.status == "CONFIRMED":
            public["rows"] = result["rows"]
        return public

def demo():
    k = load_knowledge()
    db = fixture()
    try:
        service = QueryService(db, k)
        requests = [
            ("Q1", "analyst", {"metric_term": "借阅笔数", "dimension_term": "类别", "month": "2026-01"}),
            ("Q2", "north_reader", {"metric_term": "借阅笔数", "dimension_term": "分馆", "month": "2026-01"}),
            ("Q3", "north_reader", {"metric_term": "借阅笔数", "dimension_term": "类别", "month": "2026-01"}),
            ("Q4", "analyst", {"metric_term": "借阅", "dimension_term": "总计", "month": "2026-01"}),
        ]
        for q, actor, req in requests:
            print(json.dumps(service.query(question_id=q, request=req,
                  work_order=client_work_order(q, req, k), actor=actor), ensure_ascii=False))
    finally:
        db.close()

if __name__ == "__main__":
    demo()
