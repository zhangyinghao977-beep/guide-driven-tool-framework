"""Shared symbolic catalog, dependency traversal, and Guide registration.
Graph.load() preserves the historical sample catalog convenience; business Tools
own query compilation and execution.
"""
import copy
from collections import defaultdict
from collections.abc import Mapping
from types import MappingProxyType
from pathlib import Path
import sqlite3
from framework import Guide, Node, Step
from bitmap_graph import BitmapGraph, MaskConstraints
from knowledge_catalog import load_catalog

RELATIONS = {
    "belongs_to": ("field", "table"),
    "predicate_field": ("predicate", "field"),
    "requires_rule": (("field", "join", "scenario", "usage"), "predicate"),
    "usage_of": ("usage", ("field", "table")),
    "uses_usage": (("metric", "dimension"), "usage"),
    "query_root": ("scenario", "table"),
    "query_access_field": ("scenario", "field"),
    "join_left": ("join", "field"), "join_right": ("join", "field"),
    "uses_field": (("metric", "dimension"), "field"),
    "requires_join": (("dimension", "metric"), "join"),
    "allows_metric": ("scenario", "metric"),
    "allows_dimension": ("scenario", "dimension"),
    "entry_guide": ("scenario", "guide"),
    "calls": ("guide", "tool"), "includes": ("guide", "guide"),
}
DEPENDENCIES = {"belongs_to", "predicate_field", "requires_rule", "join_left",
                "join_right", "uses_field", "requires_join", "usage_of", "uses_usage"}

class Conflict(ValueError):
    pass

class JoinFieldConflict(Conflict):
    pass

class CatalogView(Mapping):
    """Detached per-object reads, without copying the whole catalog per lookup."""
    def __init__(self,objects):
        self._objects=objects
    def __iter__(self): return iter(self._objects)
    def __len__(self): return len(self._objects)
    def __contains__(self,key): return key in self._objects
    def __getitem__(self,key): return copy.deepcopy(self._objects[key])
    def __deepcopy__(self,memo): return copy.deepcopy(self._objects,memo)

class Graph:
    def __init__(self, data, relation_types=None, dependency_relations=()):
        custom=relation_types or {}
        if any(key in RELATIONS and RELATIONS[key]!=value for key,value in custom.items()):
            raise ValueError("cannot change an existing relation type")
        self.relation_types = {**RELATIONS, **custom}
        if not set(dependency_relations) <= set(self.relation_types):
            raise ValueError("dependency relation has no registered type")
        self.dependency_relations=frozenset(DEPENDENCIES | set(dependency_relations))
        self._sealed=False
        self.release = data["release"]
        self._objects = copy.deepcopy(data["objects"])
        self.objects = CatalogView(self._objects)
        self.out, self.back = defaultdict(list), defaultdict(list)
        self.aliases = defaultdict(set)
        self._bitmap = None
        for id_, node in self._objects.items():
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
        for id_,node in self._objects.items():
            if node["kind"]=="usage":
                owner=self.one(id_,"usage_of")
                kind=self.node(owner)["kind"]
                if not isinstance(node.get("frame"),str) or not node["frame"]:
                    raise ValueError("usage must declare a reference frame")
                if kind=="field" and (not isinstance(node.get("operation"),str) or not node["operation"]):
                    raise ValueError("field usage must declare an operation")
                if kind=="table" and "operation" in node:
                    raise ValueError("table usage is frame scoped, not a single operation")

        for id_, node in self._objects.items():
            if node["kind"] != "join" or "field_use_rules" not in node:
                continue
            rules = node["field_use_rules"]
            if not isinstance(rules, list):
                raise ValueError("invalid relationship field-use rules")
            endpoints = {self.one(self.one(id_, side), "belongs_to") for side in ("join_left", "join_right")}
            for rule in rules:
                if (not isinstance(rule, dict) or not {"table", "operation"} <= set(rule)
                        or set(rule) - {"table", "operation", "allow", "require", "deny"}
                        or rule["table"] not in endpoints
                        or rule["operation"] not in {"project", "aggregate", "filter", "join"}):
                    raise ValueError("invalid relationship field-use scope")
                for name in ("allow", "require", "deny"):
                    values = rule.get(name, [])
                    if (not isinstance(values, list) or any(not isinstance(f, str) for f in values)
                            or len(values) != len(set(values))):
                        raise ValueError("invalid relationship field set")
                    for f in values:
                        self.node(f, "field")
                        if self.one(f, "belongs_to") != rule["table"]:
                            raise ValueError("field outside relationship-rule scope")

    def seal(self):
        """Activate a snapshot. Edits require a new graph/publication."""
        if not self._sealed:
            self.out=MappingProxyType({key:tuple(value) for key,value in self.out.items()})
            self.back=MappingProxyType({key:tuple(value) for key,value in self.back.items()})
            self.aliases=MappingProxyType({key:frozenset(value) for key,value in self.aliases.items()})
            self.relation_types=MappingProxyType(self.relation_types)
            self._sealed=True
        return self

    @classmethod
    def load(cls):
        return cls(load_catalog(Path(__file__).with_name("query_graph_v2.json")))

    def node(self, id_, kind=None):
        node = self._objects[id_]
        if kind and node["kind"] != kind:
            raise ValueError("wrong knowledge object type")
        return copy.deepcopy(node)

    def add_edge(self, source, relation, target):
        if self._sealed:
            raise ValueError("published snapshot is immutable")
        left, right = self.relation_types[relation]
        actual_left,actual_right=self._objects[source]["kind"],self._objects[target]["kind"]
        if (actual_left not in ((left,) if isinstance(left,str) else left)
                or actual_right not in ((right,) if isinstance(right,str) else right)):
            raise ValueError("invalid edge types")
        if (relation, target) not in self.out[source]:
            self.out[source].append((relation, target))
            self.back[target].append((relation, source))
            self._bitmap = None

    def related(self, id_, relation):
        return tuple(sorted(t for rel, t in self.out.get(id_,()) if rel == relation))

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
        return tuple(sorted(g for rel, g in self.back.get(tool_id,()) if rel == "calls"))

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
            if id_ not in self._objects:
                raise KeyError(id_)
            ret.add(id_)
            todo.extend(t for rel, t in self.out.get(id_,()) if rel in self.dependency_relations)
        return tuple(sorted(ret))

    def usages(self, owner):
        return tuple(sorted(u for rel,u in self.back.get(owner,()) if rel=="usage_of"))

    def scoped_dependencies(self,seeds,frame):
        """A table-global rule applies only in its explicitly declared frame."""
        resolved=set(self.dependency_closure(seeds))
        while True:
            selected=set()
            for key in resolved:
                kind=self._objects[key]["kind"]
                if kind=="usage":
                    if self._objects[key]["frame"]!=frame:
                        raise ValueError("usage reference frame mismatch")
                if kind=="table":
                    options=self.usages(key)
                    if options:
                        applicable={u for u in options if self._objects[u]["frame"]==frame}
                        if not applicable:
                            raise ValueError("table usage not registered for reference frame")
                        selected.update(applicable)
            new=set(self.dependency_closure(selected))-resolved
            if not new:
                return tuple(sorted(resolved))
            resolved.update(new)

    def join_field_constraints(self, metric, dimension, refs):
        """Registered relationship-local constraints on field-use atoms.

        Restrict only the named table and operation; intersect allowed sets,
        union required and forbidden sets, and subtract forbidden bits in the
        declared universe. These are business-use rules, never user grants.
        """
        operation = self.node(metric, "metric")["operation"]
        uses = {
            "aggregate": set(self.related(metric, "uses_field")),
            "project": set(self.related(dimension, "uses_field")),
            "filter": {self.one(r, "predicate_field") for r in refs["predicate"]},
            "join": {self.one(j, end) for j in refs["join"] for end in ("join_left", "join_right")},
        }
        # Current grammar has only aggregated measures, not arbitrary SQL.
        if operation not in ("sum", "count", "count_distinct"):
            raise ValueError("unsupported field-use operation")
        idx = self.bitmap
        combined = {}
        for j in refs["join"]:
            for rule in self.node(j, "join").get("field_use_rules", []):
                scope, purpose = rule["table"], rule["operation"]
                key = (scope, purpose)
                if key not in combined:
                    universe = idx.mask(f for rel, f in self.back.get(scope, ()) if rel == "belongs_to")
                    combined[key] = MaskConstraints.unrestricted(universe)
                combined[key] = combined[key].conjoin(
                    allow=idx.mask(rule["allow"]) if "allow" in rule else None,
                    require=idx.mask(rule.get("require", [])), deny=idx.mask(rule.get("deny", [])))
        for (_, purpose), constraint in combined.items():
            actual = idx.mask(uses[purpose]) & constraint.universe
            if not constraint.accepts(actual):
                raise JoinFieldConflict("registered JOIN field-use constraints have no solution for this plan")

    def requirements(self, metric, dimension, scenario="scenario.monthly"):
        self.node(scenario, "scenario")
        if metric not in self.related(scenario, "allows_metric") or dimension not in self.related(scenario, "allows_dimension"):
            raise ValueError("selection outside scenario")
        frame=self.node(scenario).get("frame")
        # A field may have many use leaves. Explicitly select a leaf, never
        # inherit all neighboring uses or promote one to a table-wide rule.
        for consumer in (metric,dimension):
            fields=self.related(consumer,"uses_field")
            choices=self.related(consumer,"uses_usage")
            owners={}
            for usage in choices:
                obj=self.node(usage,"usage")
                owner=self.one(usage,"usage_of")
                if owner not in fields or obj["frame"]!=frame or owner in owners:
                    raise ValueError("invalid or ambiguous field usage")
                operation=self.node(consumer).get("operation","group")
                if obj["operation"]!=operation:
                    raise ValueError("field usage operation mismatch")
                owners[owner]=usage
            if any(self.usages(f) and f not in owners for f in fields):
                raise ValueError("field usage must be explicitly registered")
        seeds = [metric, dimension, *self.related(scenario, "requires_rule")]
        dep = self.scoped_dependencies(seeds,frame)
        result = {kind: [id_ for id_ in dep if self._objects[id_]["kind"] == kind]
                  for kind in ("field", "predicate", "join", "table")}
        if any(self._objects[id_]["kind"]=="usage" for id_ in dep):
            result["usage"]=[id_ for id_ in dep if self._objects[id_]["kind"]=="usage"]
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
        if any("field_use_rules" in self._objects[j] for j in result["join"]):
            self.join_field_constraints(metric, dimension, result)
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

