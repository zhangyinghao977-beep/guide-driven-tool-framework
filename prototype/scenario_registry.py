"""Discover published scenario declarations and bind them without changing MainGuide.

Trusted, local, additive JSON manifests only. New executable capabilities require
a separately approved adapter and binding; declaring a scene never grants access.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from knowledge_catalog import load_catalog, merge_scene_patches, SCENE_PATCH_FIELDS
from capability_adapters import validate_query_scene, QUERY_IDS as QUERY_TOOL_IDS
from graph_query import Graph, QueryService, client_order
from query_extensions import EXT_GRANTS, fixture

CAPABILITIES = {"library.query.read": QUERY_TOOL_IDS}
CAPABILITY_GRANTS = {actor: frozenset({"library.query.read"}) for actor in EXT_GRANTS}
REQUIRED_FIELDS = SCENE_PATCH_FIELDS  # Compatibility for older callers.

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
            raw, scenes, fingerprint = merge_scene_patches(self.base, manifests, CAPABILITIES)
            if self.fingerprint == fingerprint:
                self.last_error = None
                return True
            graph = Graph(raw)
            for m in scenes.values():
                scenario = m["scenario"]
                graph.node(scenario,"scenario")
                guide = graph.one(scenario,"entry_guide")
                # Static binding and transition validation: no handler executes here.
                bindings = {id_: (lambda c: None) for id_ in CAPABILITIES[m["capability"]]}
                graph.build_guide(guide, bindings)
                validate_query_scene({"context":{"scenario":scenario}, "guide":guide}, graph)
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
