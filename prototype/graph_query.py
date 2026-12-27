"""Data query v2: registered knowledge graph, guide/tool bindings and SQL execution.

Local synthetic demonstration only. The catalog is trusted and versioned as a
snapshot; this is not a production editor, authentication system or SQL parser.
"""
import copy
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import sqlite3
from framework import Guide, MainGuide, Node, Step
from bitmap_graph import BitmapGraph, UnknownConstraint
from knowledge_catalog import load_catalog
from sql_scope import ScopeViolation, verify_sql_scope, registered_query_scope

# Historical imports remain available for existing examples and tests.
from knowledge_graph import Graph, Conflict, JoinFieldConflict, RELATIONS, DEPENDENCIES

def prepare_table_candidates(req, graph, scenario="scenario.monthly"):
    """Internal measure-owner candidates, before JOIN closure, never an access grant.

    An optional structured table constraint applies to the metric-owning table
    role only. Other required tables remain in the selected plan's closure.
    """
    idx = graph.bitmap
    options = idx.decode(idx.match("metric", req.get("metric_term"), scenario))
    metric_tables = {m: idx.owners((graph.one(m,"uses_field"),)) for m in options}
    scope = 0
    for mask in metric_tables.values():
        scope |= mask
    try:
        selected = idx.table_mask(req["table_constraints"], scope) if "table_constraints" in req else scope
    except UnknownConstraint:
        # Unknown, including NOT unknown, must trigger clarification, not broaden.
        return (), ()
    remaining = tuple(m for m in options if metric_tables[m] & selected)
    return remaining, idx.decode(selected)

def prepare(req, graph, scenario="scenario.monthly"):
    metrics, _ = prepare_table_candidates(req, graph, scenario)
    return {"metric":metrics,
            "dimension":graph.bitmap.decode(graph.bitmap.match("dimension",req.get("dimension_term"),scenario))}

def inspect(req, candidates, graph, scenario="scenario.monthly"):
    # A proposed candidate list cannot bypass the reference-scope constraints.
    if candidates != prepare(req, graph, scenario):
        return None
    chosen = {}
    for k, values in candidates.items():
        sel = req.get(k + "_choice")
        if sel is None and len(values) == 1:
            sel = values[0]
        if sel not in values:
            return None
        chosen[k] = sel
    month = req.get("month")
    try:
        if month != date.fromisoformat(month + "-01").strftime("%Y-%m"):
            return None
    except (ValueError, TypeError):
        return None
    if (chosen["metric"] not in graph.related(scenario, "allows_metric") or
            chosen["dimension"] not in graph.related(scenario, "allows_dimension")):
        return None
    return {"version": graph.release, "guide": graph.one(scenario, "entry_guide"),
            "scenario": scenario, **chosen, "month": month,
            "requirements": graph.requirements(**chosen, scenario=scenario)}

def client_order(qid, request, graph, scenario="scenario.monthly"):
    try:
        order = inspect(request, prepare(request, graph, scenario), graph, scenario)
    except Conflict:
        return None
    return {"question_id": qid, **order} if order is not None else None

@dataclass(frozen=True)
class Grant:
    fields: frozenset
    branches: tuple
    metrics: frozenset
    dimensions: frozenset
    banned: frozenset = frozenset({"field.loans.member_id"})

FIELDS = frozenset("field." + t for t in ("loans.loan_id", "loans.book_id", "loans.branch",
    "loans.month", "loans.status", "loans.returned_at", "books.book_id", "books.category", "books.active"))
METRICS = frozenset({"metric.loan_count", "metric.distinct_books", "metric.returned_count"})
DIMS = frozenset({"dimension.branch", "dimension.category", "dimension.total"})
GRANTS = {
    "analyst": Grant(FIELDS, ("North", "South"), METRICS, DIMS),
    "north_reader": Grant(frozenset(f for f in FIELDS if f.startswith("field.loans.")), ("North",),
                          METRICS, DIMS - {"dimension.category"}),
}

def plan_for(order):
    return copy.deepcopy({key: order[key] for key in ("scenario", "metric", "dimension", "month", "requirements")})

def check_access(order, graph, grant):
    if grant is None or not grant.branches:
        return False
    expected = graph.requirements(order["metric"], order["dimension"], scenario=order["scenario"])
    # Exact authorized branch predicate on the registered scope field.
    # A requested or similarly named field cannot select the access boundary.
    _,scope_field=registered_query_scope(graph,order["scenario"])
    branch_rules=[r for r in expected["predicate"]
                  if graph.one(r,"predicate_field")==scope_field and
                  graph.node(r)=={"kind":"predicate","operator":"in",
                                 "parameter":"authorized_branches","placement":"where"}]
    if (order["requirements"] != expected or order["metric"] not in grant.metrics or
            order["dimension"] not in grant.dimensions or len(branch_rules)!=1):
        return False
    required = set(expected["field"])
    return required <= grant.fields and not required & grant.banned

def identifier(s):
    if not isinstance(s, str) or not s.isascii() or not s.replace("_", "").isalnum() or not s[0].isalpha():
        raise ValueError("unsupported identifier")
    return '"' + s + '"'

def compiler(plan, graph, grant):
    if plan["requirements"] != graph.requirements(plan["metric"], plan["dimension"], scenario=plan["scenario"]):
        raise ValueError("incomplete plan requirements")
    requirements = plan["requirements"]
    def sql_field(id_):
        if id_ not in requirements["field"]:
            raise ValueError("field is outside requirements")
        field = graph.node(id_, "field")
        table = graph.node(graph.one(id_, "belongs_to"), "table")
        return identifier(table["alias"]) + "." + identifier(field["physical"])
    def predicate(id_):
        rule = graph.node(id_, "predicate")
        lhs = sql_field(graph.one(id_, "predicate_field"))
        if "parameter" in rule:
            value = {"month": plan["month"], "authorized_branches": grant.branches}[rule["parameter"]]
        else:
            value = rule["value"]
        if rule["operator"] == "eq":
            return lhs + " = ?", [value]
        if rule["operator"] == "in" and isinstance(value, tuple) and value:
            return lhs + " IN (" + ",".join("?" for _ in value) + ")", list(value)
        raise ValueError("unsupported predicate")
    metric = graph.node(plan["metric"], "metric")
    measure = sql_field(graph.one(plan["metric"], "uses_field"))
    aggregate = {"count": f"COUNT({measure})", "count_distinct": f"COUNT(DISTINCT {measure})", "sum": f"SUM({measure})"}[metric["operation"]]
    dims = graph.related(plan["dimension"], "uses_field")
    if len(dims) > 1:
        raise ValueError("unsupported dimension")
    dim = sql_field(dims[0]) if dims else None
    projection = f"{dim} AS group_key, {aggregate} AS value" if dim else f"{aggregate} AS value"
    root,_=registered_query_scope(graph,plan["scenario"])
    base = graph.node(root, "table")
    sql = f"SELECT {projection} FROM {identifier(base['physical'])} {identifier(base['alias'])}"
    params, join_predicates, tables = [], set(), {root}
    existence_tables, existence_filters = set(), []
    for id_ in requirements["join"]:
        j = graph.node(id_, "join")
        left, right = graph.one(id_, "join_left"), graph.one(id_, "join_right")
        left_table, right_table = graph.one(left, "belongs_to"), graph.one(right, "belongs_to")
        if j["join_type"] == "exists":
            if (j["cardinality"] != "one_to_many" or j["operator"] != "eq" or
                    left_table not in tables or right_table in tables or right_table in existence_tables):
                raise ValueError("unsupported existence relationship")
            # Child rows serve as evidence of existence, not rows at the parent grain.
            table = graph.node(right_table, "table")
            expr = (f"EXISTS (SELECT 1 FROM {identifier(table['physical'])} {identifier(table['alias'])}"
                    f" WHERE {sql_field(left)} = {sql_field(right)}")
            existence_tables.add(right_table)
            values = []
            for rule in graph.related(id_, "requires_rule"):
                if graph.node(rule)["placement"] != "exists":
                    raise ValueError("unbound existence predicate")
                rule_table = graph.one(graph.one(rule, "predicate_field"), "belongs_to")
                if rule_table not in {left_table, right_table}:
                    raise ValueError("existence predicate references unrelated table")
                clause, bound = predicate(rule)
                expr += " AND " + clause
                values.extend(bound)
                join_predicates.add(rule)
            existence_filters.append((expr + ")", values))
            continue
        if (j["cardinality"] != "many_to_one" or j["join_type"] != "inner" or j["operator"] != "eq" or
                left_table not in tables or right_table in tables or right_table in existence_tables):
            raise ValueError("unsupported join shape")
        table = graph.node(right_table, "table")
        sql += f" JOIN {identifier(table['physical'])} {identifier(table['alias'])} ON {sql_field(left)} = {sql_field(right)}"
        tables.add(right_table)
        for rule in graph.related(id_, "requires_rule"):
            if graph.node(rule)["placement"] == "on":
                expr, values = predicate(rule)
                sql += " AND " + expr
                params.extend(values)
                join_predicates.add(rule)
    if set(requirements["table"]) - (tables | existence_tables):
        raise ValueError("required table lacks join")
    # An existence-only child is not a legal source of projected/grouping fields.
    projected = [graph.one(plan["metric"], "uses_field"), *dims]
    if any(graph.one(f, "belongs_to") not in tables for f in projected):
        raise ValueError("existence-only field cannot be projected")
    where = []
    for rule in requirements["predicate"]:
        if graph.node(rule)["placement"] == "where":
            if graph.one(graph.one(rule, "predicate_field"), "belongs_to") not in tables:
                raise ValueError("where predicate lacks a visible table")
            expr, values = predicate(rule)
            where.append(expr)
            params.extend(values)
        elif rule not in join_predicates:
            raise ValueError("unbound join predicate")
    for expr, values in existence_filters:
        where.append(expr)
        params.extend(values)
    if not where:
        raise ValueError("missing filters")
    sql += " WHERE " + " AND ".join(where)
    if dim:
        sql += f" GROUP BY {dim} ORDER BY {dim}"
    return sql, params

def fixture():
    db = sqlite3.connect(":memory:")
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE books (book_id INTEGER PRIMARY KEY, category TEXT, active INTEGER, title TEXT);
    CREATE TABLE loans (loan_id INTEGER PRIMARY KEY, book_id INTEGER REFERENCES books(book_id),
      branch TEXT, month TEXT, status TEXT, returned_at TEXT, member_id TEXT);
    INSERT INTO books VALUES (1,'Fiction',1,'Paper Boat'),(2,'Science',1,'Stars'),(3,'Fiction',0,'Wind');
    INSERT INTO loans VALUES
      (1,1,'North','2026-01','returned','2026-01-04','fixture-a'),
      (2,1,'North','2026-01','cancelled','2026-01-05','fixture-b'),
      (3,2,'North','2026-01','open',NULL,'fixture-c'),
      (4,3,'South','2026-01','returned','2026-01-06','fixture-d'),
      (5,2,'South','2026-01','returned','2026-01-07','fixture-e'),
      (6,2,'South','2026-02','returned','2026-02-03','fixture-f');
    """)
    db.execute("PRAGMA query_only=ON")
    return db

class QueryService:
    def __init__(self, db, graph, grants=None, planner=None, allowed_scenarios=None):
        self.db, self.graph = db, graph
        self.grants = GRANTS if grants is None else grants
        self.planner = plan_for if planner is None else planner
        self.audit = []
        self.allowed_scenarios = {"scenario.monthly"} if allowed_scenarios is None else set(allowed_scenarios)

    def query(self, qid, request, order, actor, scenario="scenario.monthly"):
        if scenario not in self.allowed_scenarios:
            self.audit.append({"question_id": qid, "version": self.graph.release, "status": "DENIED", "sql": None, "trace": ()})
            return {"question_id": qid, "status": "DENIED", "next_action": None}
        bindings, finish = self.bind_query(qid, order, actor, scenario)
        guide = self.graph.build_guide(self.graph.one(scenario, "entry_guide"), bindings)
        return finish(MainGuide(guide).run(qid, request))

    def bind_query(self, qid, order, actor, scenario):
        if scenario not in self.allowed_scenarios:
            raise PermissionError("scene not authorized")
        graph = self.graph
        # Bind the authorization at the first actual authorization check, not
        # when creating Prepare/Inspect. Later checks use that operation's
        # immutable grant; a later revocation affects the next operation.
        checked = []
        compiled = {}
        result = {}
        def authorization():
            if not checked:
                current = self.grants.get(actor)
                checked.append(None if current is None else Grant(
                    frozenset(current.fields), tuple(current.branches),
                    frozenset(current.metrics), frozenset(current.dimensions),
                    frozenset(current.banned)))
            return checked[0]
        def prep(c):
            return Step("ready", {"candidates": prepare(c["request"], graph, scenario)})
        def insp(c):
            try:
                rebuilt = inspect(c["request"], c["candidates"], graph, scenario)
            except JoinFieldConflict:
                result["constraint_error"] = "REGISTERED_JOIN_FIELD_CONFLICT"
                return Step("conflict")
            except Conflict:
                return Step("conflict")
            if rebuilt is None:
                return Step("clarify")
            if order != {"question_id": c["operation_id"], **rebuilt}:
                return Step("reject")
            return Step("accepted", {"order": rebuilt})
        def access(c):
            return Step("allowed" if check_access(c["order"], graph, authorization()) else "denied")
        def plan(c):
            return Step("proposed", {"plan": self.planner(copy.deepcopy(c["order"]))})
        def scoped_sql(c, grant):
            if "artifact" not in compiled:
                sql, params = compiler(c["plan"], graph, grant)
                # Freeze the same artifact used by Verify and Execute.
                compiled["artifact"] = (sql, tuple(params))
            sql, params = compiled["artifact"]
            try:
                verify_sql_scope(sql, params, c["order"], graph, grant)
            except ScopeViolation:
                result["verification_error"] = "SQL_SCOPE_MISMATCH"
                raise
            return sql, params
        def verify(c):
            grant = authorization()
            if c["plan"] != plan_for(c["order"]) or not check_access(c["order"], graph, grant):
                return Step("denied")
            try:
                scoped_sql(c, grant)
            except ScopeViolation:
                return Step("denied")
            return Step("verified")
        def execute(c):
            # Independently recheck the actual artifact; a new Guide omitting
            # Verify cannot bypass this final execution boundary.
            grant = authorization()
            if c["plan"] != plan_for(c["order"]) or not check_access(c["order"], graph, grant):
                raise ValueError("execution boundary rejected plan")
            sql, params = scoped_sql(c, grant)
            result["sql"] = sql
            cursor = self.db.execute(sql, params)
            names = [f[0] for f in cursor.description]
            result["rows"] = [dict(zip(names, row)) for row in cursor.fetchall()]
            return Step("done")
        bindings = dict(zip(["tool.prepare", "tool.inspect", "tool.access", "tool.plan", "tool.verify", "tool.execute"],
                            [prep, insp, access, plan, verify, execute]))
        def finish(receipt):
            status, next_action = receipt.status, receipt.next_action
            if status == "CONFIRMED" and "rows" not in result:
                status, next_action = "GUIDE_EXCEPTION", "manual_review"
            self.audit.append({"question_id": qid, "version": graph.release, "status": status,
                               "sql": result.get("sql"), "trace": receipt.trace,
                               **({"verification_error":result["verification_error"]}
                                  if "verification_error" in result else {}),
                               **({"constraint_error":result["constraint_error"]} if "constraint_error" in result else {})})
            reply = {"question_id": qid, "status": status, "next_action": next_action}
            if "constraint_error" in result:
                reply["reason"] = result["constraint_error"]
            if status == "CONFIRMED":
                reply["rows"] = result["rows"]
            return reply
        return bindings, finish


if __name__ == "__main__":
    graph = Graph.load()
    db = fixture()
    try:
        service = QueryService(db, graph)
        for q, actor, metric, dimension in [
            ("G1", "analyst", "归还笔数", "总计"),
            ("G2", "analyst", "归还笔数", "类别"),
            ("G3", "north_reader", "归还笔数", "类别"),
            ("G4", "analyst", "借阅", "分馆")
        ]:
            req = {"metric_term": metric, "dimension_term": dimension, "month": "2026-01"}
            order = client_order(q, req, graph)
            reply = service.query(q, req, order, actor)
            print(json.dumps(reply, ensure_ascii=False))
            if reply["status"] == "CONFIRMED":
                print(json.dumps({"demo_catalog_refs": order["requirements"]}, ensure_ascii=False))
        print("declared tool -> guide:", graph.tool_guides("tool.inspect"))
        print("guide -> declared tools:", graph.guide_tools("guide.query.main"))
    finally:
        db.close()

