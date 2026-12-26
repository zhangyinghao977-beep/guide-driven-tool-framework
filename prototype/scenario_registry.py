"""Discover published scenario declarations and bind them without changing MainGuide.

Trusted, local, additive JSON manifests only. New executable capabilities require
a separately approved adapter and binding; declaring a scene never grants access.
"""
import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from knowledge_catalog import load_catalog
from graph_query import Graph, QueryService, client_order
from query_extensions import EXT_GRANTS, fixture

QUERY_TOOL_IDS = frozenset({"tool.prepare", "tool.inspect", "tool.access", "tool.plan",
                            "tool.verify", "tool.execute"})
CAPABILITIES = {"library.query.read": QUERY_TOOL_IDS}
CAPABILITY_GRANTS = {actor: frozenset({"library.query.read"}) for actor in EXT_GRANTS}
REQUIRED_FIELDS = {"base_release","scene_id","aliases","scenario","capability","objects","edges"}

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

class Registry:
    def __init__(self, directory, base_path=None):
        self.directory = Path(directory)
        self.base = load_catalog(base_path or Path(__file__).with_name("query_graph_v3.json"))
        self.graph = None
        self.scenes = {}
        self.fingerprint = None
        self.last_error = None   # Internal diagnostics, not a caller response.
        self.refresh()

    def refresh(self):
        """Load complete candidate snapshot; publish in memory only after all checks."""
        try:
            manifests = [read_json(p) for p in sorted(self.directory.glob("*.json"))]
            snapshot = json.dumps({"base": self.base, "manifests": manifests}, sort_keys=True, ensure_ascii=False)
            fingerprint = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
            if self.fingerprint == fingerprint:
                self.last_error = None
                return True
            raw = copy.deepcopy(self.base)
            scenes = {}
            scenario_refs = set()
            for m in manifests:
                if set(m) != REQUIRED_FIELDS or m["base_release"] != self.base["release"]:
                    raise ValueError("unknown manifest schema or base version")
                if (not isinstance(m["scene_id"], str) or not m["scene_id"] or m["scene_id"] in scenes
                        or not isinstance(m["aliases"], list) or not m["aliases"]
                        or any(not isinstance(a, str) or not a for a in m["aliases"])
                        or len(m["aliases"]) != len(set(m["aliases"])) or m["scenario"] in scenario_refs):
                    raise ValueError("invalid or duplicate scene or alias")
                if m["capability"] not in CAPABILITIES:
                    raise ValueError("unregistered executable capability")
                objects, edges = m["objects"], m["edges"]
                if set(objects) & set(raw["objects"]):
                    raise ValueError("additive manifest cannot overwrite existing knowledge")
                # Every patch edge must originate from a newly registered object.
                # A new scene can reference existing definitions, but cannot edit them.
                if any(e["from"] not in objects for e in edges):
                    raise ValueError("manifest cannot amend existing object's relations")
                raw["objects"].update(copy.deepcopy(objects))
                raw["edges"].extend(copy.deepcopy(edges))
                scenario_refs.add(m["scenario"])
                scenes[m["scene_id"]] = m
            raw["release"] += "+" + fingerprint[:16]
            graph = Graph(raw)
            for m in scenes.values():
                scenario = m["scenario"]
                graph.node(scenario,"scenario")
                guide = graph.one(scenario,"entry_guide")
                # Static binding and transition validation: no handler executes here.
                bindings = {id_: (lambda c: None) for id_ in CAPABILITIES[m["capability"]]}
                graph.build_guide(guide, bindings)
                metric_ids = graph.related(scenario,"allows_metric")
                dimension_ids = graph.related(scenario,"allows_dimension")
                if not metric_ids or not dimension_ids:
                    raise ValueError("scene has no declared query scope")
                for metric in metric_ids:
                    for dimension in dimension_ids:
                        graph.requirements(metric, dimension, scenario=scenario)
            # Single-process snapshot replacement, not a distributed publication transaction.
            self.graph, self.scenes, self.fingerprint = graph, scenes, fingerprint
            self.last_error = None
            return True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            if self.graph is None:
                raise ValueError("initial published directory is not valid") from exc
            return False

    def visible_matches(self, term, actor, capability_grants):
        authorized = capability_grants.get(actor, frozenset())
        return [scene for scene in self.scenes.values()
                if term in scene["aliases"] and scene["capability"] in authorized]

class Host:
    def __init__(self, db, registry, grants=None, capability_grants=None):
        self.db, self.registry = db, registry
        self.grants = EXT_GRANTS if grants is None else grants
        self.capability_grants = CAPABILITY_GRANTS if capability_grants is None else capability_grants
        self.audit = []

    def dispatch(self, qid, actor, scenario_term, request):
        # Scan at dispatch; no dispatcher restart or manual menu change is required.
        # Invalid candidate manifests leave the previous working snapshot active.
        self.registry.refresh()
        matches = self.registry.visible_matches(scenario_term, actor, self.capability_grants)
        if actor not in self.grants or not matches:
            return {"question_id":qid, "status":"NOT_AVAILABLE", "next_action":None}
        if len(matches) != 1:
            return {"question_id":qid, "status":"NEEDS_CLARIFICATION", "next_action":"confirm_scene"}
        scene = matches[0]
        graph = self.registry.graph
        scenario = scene["scenario"]
        order = client_order(qid, request, graph, scenario)
        service = QueryService(self.db, graph, grants=self.grants, allowed_scenarios={scenario})
        reply = service.query(qid, request, order, actor, scenario=scenario)
        self.audit.extend(service.audit)
        return reply

if __name__ == "__main__":
    published = Path(__file__).with_name("published_scenes")
    request = {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}
    with TemporaryDirectory() as directory:
        target = Path(directory)
        # Same host, tools and dispatcher across both sides of the registration.
        (target/"00_monthly.json").write_bytes((published/"00_monthly.json").read_bytes())
        reg, db = Registry(target), fixture()
        try:
            host = Host(db, reg)
            print("existing before:", host.dispatch("q1","analyst","月度借阅查询",request))
            print("new before:", host.dispatch("q2","analyst","北馆归还核对",request))
            (target/"10_north_returns.json").write_bytes((published/"10_north_returns.json").read_bytes())
            print("new after:", host.dispatch("q3","analyst","北馆归还核对",request))
            print("existing after:", host.dispatch("q4","analyst","月度借阅查询",request))
        finally:
            db.close()
