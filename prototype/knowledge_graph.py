"""Shared symbolic catalog, dependency traversal, and Guide registration.
Graph.load() preserves the historical sample catalog convenience; business Tools
own query compilation and execution.
"""
import copy
from collections import defaultdict
from pathlib import Path
import sqlite3
from framework import Guide, Node, Step
from bitmap_graph import BitmapGraph
from knowledge_catalog import load_catalog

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

