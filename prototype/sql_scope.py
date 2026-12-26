"""Independent final SQL/access-scope check for the closed graph-query grammar.

Not a general SQL parser. Unknown syntax fails closed. Compare actual parsed
identifiers, relation shape, conjunctive predicates and bound values with an
independently derived contract from confirmed knowledge and the checked grant.
No SQL is generated here, and the compiler is not called by this verifier.
"""
import re


class ScopeViolation(ValueError):
    pass


TOKEN = re.compile(r'\s+|"[A-Za-z][A-Za-z0-9_]*"|[A-Za-z_][A-Za-z0-9_]*|1|[(),.=?]')


def conjunction(clauses):
    # AND ordering is immaterial; keep duplicate clauses rather than erasing
    # them, and include the bound value with each predicate.
    return tuple(sorted(clauses, key=repr))


def typed(value):
    if type(value) not in (str, int, bool, float, type(None)):
        raise ScopeViolation("unsupported bound value")
    return (type(value).__name__, value)


class Reader:
    def __init__(self, sql, params):
        if not isinstance(sql, str) or not isinstance(params, (list, tuple)):
            raise ScopeViolation("invalid compiled artifact")
        self.tokens = []
        pos = 0
        while pos < len(sql):
            match = TOKEN.match(sql, pos)
            if match is None:
                raise ScopeViolation("unsupported SQL token")
            token = match.group()
            if not token.isspace():
                self.tokens.append(token)
            pos = match.end()
        self.pos = self.bound = 0
        self.params = params

    def take(self, token):
        if self.pos < len(self.tokens) and self.tokens[self.pos].upper() == token.upper():
            self.pos += 1
            return True
        return False

    def expect(self, token):
        if not self.take(token):
            raise ScopeViolation("unexpected SQL structure")

    def identifier(self):
        if self.pos >= len(self.tokens):
            raise ScopeViolation("missing identifier")
        token = self.tokens[self.pos]
        if not token.startswith('"'):
            raise ScopeViolation("identifier must be quoted")
        self.pos += 1
        return token[1:-1]

    def field(self):
        alias = self.identifier()
        self.expect(".")
        return alias, self.identifier()

    def table(self):
        return self.identifier(), self.identifier()

    def param(self):
        self.expect("?")
        if self.bound >= len(self.params):
            raise ScopeViolation("missing SQL parameter")
        value = typed(self.params[self.bound])
        self.bound += 1
        return value

    def condition(self, allow_exists=False):
        if allow_exists and self.take("EXISTS"):
            self.expect("(")
            self.expect("SELECT")
            self.expect("1")
            self.expect("FROM")
            table = self.table()
            self.expect("WHERE")
            clauses = self.conditions()
            self.expect(")")
            return ("exists", table, clauses)
        left = self.field()
        if self.take("="):
            if self.pos < len(self.tokens) and self.tokens[self.pos] == "?":
                return ("eq", left, ("param", self.param()))
            return ("eq", left, ("field", self.field()))
        self.expect("IN")
        self.expect("(")
        values = [self.param()]
        while self.take(","):
            values.append(self.param())
        self.expect(")")
        return ("in", left, tuple(values))

    def conditions(self, allow_exists=False):
        out = [self.condition(allow_exists)]
        while self.take("AND"):
            out.append(self.condition(allow_exists))
        return conjunction(out)

    def statement(self):
        self.expect("SELECT")
        dim = None
        if self.pos < len(self.tokens) and self.tokens[self.pos].startswith('"'):
            dim = self.field()
            self.expect("AS")
            self.expect("group_key")
            self.expect(",")
        if self.take("COUNT"):
            self.expect("(")
            operation = "count_distinct" if self.take("DISTINCT") else "count"
        else:
            self.expect("SUM")
            self.expect("(")
            operation = "sum"
        measure = self.field()
        self.expect(")")
        self.expect("AS")
        self.expect("value")
        self.expect("FROM")
        base = self.table()
        joins = []
        while self.take("JOIN"):
            target = self.table()
            self.expect("ON")
            joins.append((target, self.conditions()))
        self.expect("WHERE")
        filters = self.conditions(allow_exists=True)
        group = order = None
        if self.take("GROUP"):
            self.expect("BY")
            group = self.field()
            self.expect("ORDER")
            self.expect("BY")
            order = self.field()
        if self.pos != len(self.tokens) or self.bound != len(self.params):
            raise ScopeViolation("trailing syntax or unbound SQL parameter")
        return (operation, measure, dim, base, tuple(joins), filters, group, order)


def registered_query_scope(graph,scenario):
    """Root and access field are registered together. The library sample's
    original identifiers remain a deliberate legacy compatibility contract.
    New schemas must explicitly register both references.
    """
    roots=graph.related(scenario,"query_root")
    access=graph.related(scenario,"query_access_field")
    if not roots and not access and graph.node(scenario).get("frame") is None:
        root,field="table.loans","field.loans.branch"
        graph.node(root,"table");graph.node(field,"field")
    elif len(roots)==len(access)==1:
        root,field=roots[0],access[0]
    else:
        raise ScopeViolation("incomplete query scope registration")
    if graph.one(field,"belongs_to")!=root:
        raise ScopeViolation("access field is not on the registered root")
    return root,field

def expected_contract(order, graph, grant):
    """Read registered facts; retain predicate ownership/placement separately.

    One registered root, one measure and at most one grouping field.
    These restrictions are intentional, not inferred SQL.
    """
    refs = graph.requirements(order["metric"], order["dimension"], order["scenario"])

    def table(key):
        obj = graph.node(key, "table")
        return obj["physical"], obj["alias"]

    def field(key):
        if key not in refs["field"] or key not in grant.fields or key in grant.banned:
            raise ScopeViolation("field outside checked access")
        obj = graph.node(key, "field")
        return table(graph.one(key, "belongs_to"))[1], obj["physical"]

    def predicate(key):
        p = graph.node(key, "predicate")
        lhs = field(graph.one(key, "predicate_field"))
        value = ({"month": order["month"], "authorized_branches": grant.branches}[p["parameter"]]
                 if "parameter" in p else p["value"])
        if p["operator"] == "eq":
            return ("eq", lhs, ("param", typed(value)))
        if p["operator"] == "in" and isinstance(value, tuple) and value:
            return ("in", lhs, tuple(map(typed, value)))
        raise ScopeViolation("unsupported registered predicate")

    # Bind each rule to its registered location, rather than merely checking
    # that a familiar field name appears somewhere in the SQL text.
    def owner(key):
        return graph.one(graph.one(key, "predicate_field"), "belongs_to")

    root,_=registered_query_scope(graph,order["scenario"])
    visible, existence = {root}, set()
    joins, exists_clauses, placed = [], [], set()
    for key in refs["join"]:
        j = graph.node(key, "join")
        left = graph.one(key, "join_left")
        right = graph.one(key, "join_right")
        left_table, right_table = graph.one(left, "belongs_to"), graph.one(right, "belongs_to")
        if left_table not in visible or right_table in visible | existence:
            raise ScopeViolation("relation outside registered visible scope")
        target = table(right_table)
        edges = [("eq", field(left), ("field", field(right)))]
        if j["operator"] != "eq":
            raise ScopeViolation("unsupported registered relation")
        shape = (j["join_type"], j["cardinality"])
        if shape == ("inner", "many_to_one"):
            placement = "on"
        elif shape == ("exists", "one_to_many"):
            placement = "exists"
        else:
            raise ScopeViolation("unsupported registered relation")
        rules = [r for r in graph.related(key, "requires_rule")
                 if graph.node(r)["placement"] == placement]
        if any(owner(r) not in (visible | {right_table} if placement == "on"
                                else {left_table,right_table}) for r in rules):
            raise ScopeViolation("relation predicate outside visible scope")
        edges.extend(predicate(r) for r in rules)
        placed.update(rules)
        if placement == "exists":
            existence.add(right_table)
            exists_clauses.append(("exists", target, conjunction(edges)))
        else:
            visible.add(right_table)
            joins.append((target, conjunction(edges)))
    if {r for r in refs["predicate"] if graph.node(r)["placement"] != "where"} != placed:
        raise ScopeViolation("unbound registered predicate")
    if set(refs["table"]) - (visible | existence):
        raise ScopeViolation("required table lacks a registered relation")
    where = [r for r in refs["predicate"] if graph.node(r)["placement"] == "where"]
    if any(owner(r) not in visible for r in where):
        raise ScopeViolation("where rule outside visible scope")
    filters = [predicate(r) for r in where] + exists_clauses
    metric = graph.node(order["metric"], "metric")
    if metric["operation"] not in ("count", "count_distinct","sum"):
        raise ScopeViolation("unsupported registered measure")
    dims = graph.related(order["dimension"], "uses_field")
    if len(dims) > 1:
        raise ScopeViolation("unsupported registered dimension")
    measure = graph.one(order["metric"], "uses_field")
    if any(graph.one(f, "belongs_to") not in visible for f in (measure, *dims)):
        raise ScopeViolation("projection outside visible scope")
    dim = field(dims[0]) if dims else None
    return (metric["operation"], field(measure), dim,
            table(root), tuple(joins), conjunction(filters), dim, dim)


def verify_sql_scope(sql, params, order, graph, grant):
    actual = Reader(sql, params).statement()
    expected = expected_contract(order, graph, grant)
    if actual != expected:
        raise ScopeViolation("compiled SQL or parameters differ from checked scope")
