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
from sql_scope import ScopeViolation, verify_sql_scope

RELATIONS = {
    "belongs_to": ("field", "table"),
    "predicate_field": ("predicate", "field"),
    "requires_rule": (("field", "join", "scenario"), "predicate"),
    "join_left": ("join", "field"), "join_right": ("join", "field"),
    "uses_field": (("metric", "dimension"), "field"),
    "requires_join": (("dimension", "metric"), "join"),
    "allows_metric": ("scenario", "metric"),
    "allows_dimension": ("scenario", "dimension"),
    "entry_guide": ("scenario", "guide"),
    "calls": ("guide", "tool"), "includes": ("guide", "guide"),
}
DEPENDENCIES = {"belongs_to", "predicate_field", "requires_rule", "join_left",
                "join_right", "uses_field", "requires_join"}

class Conflict(ValueError):
    pass

class Graph:
    def __init__(self, data, relation_types=None):
        self.relation_types = {**RELATIONS, **(relation_types or {})}
        self.release = data["release"]
        self.objects = copy.deepcopy(data["objects"])
        self.out, self.back = defaultdict(list), defaultdict(list)
        self.aliases = defaultdict(set)
        self._bitmap = None
        for id_, node in self.objects.items():
            for word in node.get("aliases", []):
                self.aliases[(node["kind"], word)].add(id_)
            if node["kind"] == "guide":
                for included in node["includes"]:
                    self.add_edge(id_, "includes", included)
                for step in node["nodes"].values():
                    self.add_edge(id_, "calls", step["tool"])
                    if step.get("finally_tool"):
                        self.add_edge(id_, "calls", step["finally_tool"])
        for edge in data["edges"]:
            self.add_edge(edge["from"], edge["relation"], edge["to"])

    @classmethod
    def load(cls):
        return cls(load_catalog(Path(__file__).with_name("query_graph_v2.json")))

    def node(self, id_, kind=None):
        node = self.objects[id_]
        if kind and node["kind"] != kind:
            raise ValueError("wrong knowledge object type")
        return node

    def add_edge(self, source, relation, target):
        left, right = self.relation_types[relation]
        actual_left = self.node(source)["kind"]
        if actual_left not in ((left,) if isinstance(left, str) else left) or self.node(target)["kind"] != right:
            raise ValueError("invalid edge types")
        if (relation, target) not in self.out[source]:
            self.out[source].append((relation, target))
            self.back[target].append((relation, source))
            self._bitmap = None

    def related(self, id_, relation):
        return tuple(sorted(t for rel, t in self.out[id_] if rel == relation))

    def one(self, id_, relation):
        matches = self.related(id_, relation)
        if len(matches) != 1:
            raise ValueError(f"expected one {relation}")
        return matches[0]

    def lookup(self, kind, word):
        return tuple(sorted(self.aliases.get((kind, word), ())))

    @property
    def bitmap(self):
        if self._bitmap is None:
            self._bitmap = BitmapGraph(self)
        return self._bitmap

    def tool_guides(self, tool_id):
        self.node(tool_id, "tool")
        return tuple(sorted(g for rel, g in self.back[tool_id] if rel == "calls"))

    def guide_tools(self, guide_id):
        self.node(guide_id, "guide")
        return self.related(guide_id, "calls")

    def dependency_closure(self, seeds):
        ret = set()
        todo = list(seeds)
        while todo:
            id_ = todo.pop()
            if id_ in ret:
                continue
            self.node(id_)
            ret.add(id_)
            todo.extend(t for rel, t in self.out[id_] if rel in DEPENDENCIES)
        return tuple(sorted(ret))

    def requirements(self, metric, dimension, scenario="scenario.monthly"):
        self.node(scenario, "scenario")
        if metric not in self.related(scenario, "allows_metric") or dimension not in self.related(scenario, "allows_dimension"):
            raise ValueError("selection outside scenario")
        seeds = [metric, dimension, *self.related(scenario, "requires_rule")]
        dep = self.dependency_closure(seeds)
        result = {kind: [id_ for id_ in dep if self.node(id_)["kind"] == kind]
                  for kind in ("field", "predicate", "join", "table")}
        # Keep all dependency tables; intersecting fields across different join
        # roles would incorrectly discard required tables.
        owners = self.bitmap.decode(self.bitmap.owners(result["field"]))
        if owners != tuple(result["table"]):
            raise ValueError("field-owner projection differs from dependency closure")
        result["table"] = list(owners)
        equality = {}
        for id_ in result["predicate"]:
            rule = self.node(id_, "predicate")
            if rule["operator"] == "eq" and "value" in rule:
                key = (rule["placement"], self.one(id_, "predicate_field"))
                if key in equality and equality[key] != rule["value"]:
                    raise Conflict("incompatible mandatory predicates")
                equality[key] = rule["value"]
        return result

    def build_guide(self, root, bindings, exception_bindings=None):
        """Resolve registered guide -> tool and tool -> guide from the same reference."""
        visited, nodes, terminals = set(), {}, {}
        def collect(id_):
            if id_ in visited:
                raise ValueError("cyclic or duplicated guide include")
            visited.add(id_)
            spec = self.node(id_, "guide")
            for sub in spec["includes"]:
                collect(sub)
            if set(nodes) & set(spec["nodes"]) or set(terminals) & set(spec["terminals"]):
                raise ValueError("duplicate node or terminal name")
            for name, step in spec["nodes"].items():
                tool_id = step["tool"]
                contract = self.node(tool_id, "tool")
                if tool_id not in bindings:
                    raise ValueError("tool has no registered runtime binding")
                if id_ not in self.tool_guides(tool_id):
                    raise ValueError("missing reverse tool reference")
                if set(step["next"]) - set(contract["outputs"]):
                    raise ValueError("guide expects undefined tool outcome")
                if set(contract["outputs"]) - set(step["next"]):
                    raise ValueError("guide omits declared tool outcome")
                mapping = step.get("on_error", {})
                if set(mapping) - set(contract.get("exceptions", [])):
                    raise ValueError("unregistered exception")
                exception_types = {"OperationalError": sqlite3.OperationalError, **(exception_bindings or {})}
                def invoke(c, tool_id=tool_id, contract=contract):
                    if not set(contract["inputs"]) <= c.keys():
                        raise ValueError("tool input missing")
                    result = bindings[tool_id](c)
                    if (not isinstance(result, Step) or result.outcome not in contract["outputs"] or
                            set(result.updates) != set(contract["outputs"][result.outcome])):
                        raise ValueError("tool output contract mismatch")
                    return result
                cleanup_id = step.get("finally_tool")
                finally_run = None
                if cleanup_id:
                    cleanup_contract = self.node(cleanup_id, "tool")
                    if cleanup_id not in bindings:
                        raise ValueError("finally tool has no registered runtime binding")
                    if id_ not in self.tool_guides(cleanup_id) or cleanup_contract["outputs"] != {"done": []}:
                        raise ValueError("invalid registered finally contract")
                    def finally_run(c, cleanup_id=cleanup_id, contract=cleanup_contract):
                        if not set(contract["inputs"]) <= c.keys():
                            raise ValueError("finally input missing")
                        result = bindings[cleanup_id](c)
                        if not isinstance(result, Step) or result.outcome != "done" or result.updates:
                            raise ValueError("finally output contract mismatch")
                nodes[name] = Node(invoke, step["next"], {exception_types[k]: v for k, v in mapping.items()},
                                   finally_run=finally_run)
            terminals.update({key: tuple(value) for key, value in spec["terminals"].items()})
        collect(root)
        return Guide(self.node(root, "guide")["entry"], nodes, terminals)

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
    # The caller cannot remove the authoritative scope predicate via the proposal.
    if (order["requirements"] != expected or order["metric"] not in grant.metrics or
            order["dimension"] not in grant.dimensions or "rule.branch_scope" not in expected["predicate"] or
            graph.one("rule.branch_scope", "predicate_field") != "field.loans.branch" or
            graph.node("rule.branch_scope") != {"kind": "predicate", "operator": "in",
                                               "parameter": "authorized_branches", "placement": "where"}):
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
    aggregate = {"count": f"COUNT({measure})", "count_distinct": f"COUNT(DISTINCT {measure})"}[metric["operation"]]
    dims = graph.related(plan["dimension"], "uses_field")
    if len(dims) > 1:
        raise ValueError("unsupported dimension")
    dim = sql_field(dims[0]) if dims else None
    projection = f"{dim} AS group_key, {aggregate} AS value" if dim else f"{aggregate} AS value"
    base = graph.node("table.loans", "table")
    sql = f"SELECT {projection} FROM {identifier(base['physical'])} {identifier(base['alias'])}"
    params, join_predicates, tables = [], set(), {"table.loans"}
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
                                  if "verification_error" in result else {})})
            reply = {"question_id": qid, "status": status, "next_action": next_action}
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

