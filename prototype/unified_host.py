"""Domain-neutral capability registration, publication and execution entry point.

JSON does not import or execute Python. A trusted application must explicitly
register an implementation and its tool IDs, separately from a scenario's
publication and the caller's authorization.
"""
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Callable
from types import MappingProxyType
from framework import MainGuide
from graph_query import Graph
from knowledge_catalog import load_catalog, merge_scene_patches, SCENE_PATCH_FIELDS

@dataclass(frozen=True)
class Session:
    request: dict
    bindings: dict
    finish: Callable
    exceptions: dict = field(default_factory=dict)

@dataclass(frozen=True)
class Capability:
    tool_ids: frozenset
    open_session: Callable
    validate_scene: Callable
    relation_types: dict = field(default_factory=dict)
    exceptions: dict = field(default_factory=dict)

class RuntimeRegistry:
    def __init__(self):
        self._capabilities = {}
        self.revision = 0
        self.registration_receipts = []

    def register(self, capability_id, capability):
        if capability_id in self._capabilities or not capability.tool_ids:
            self.registration_receipts.append({"capability":capability_id,"status":"REJECTED",
                                               "revision":self.revision})
            raise ValueError("duplicate capability or no tools")
        # Keep immutable registration IDs. One implementation can serve many scenes.
        self._capabilities[capability_id] = capability
        self.revision += 1
        receipt = {"capability":capability_id,"status":"REGISTERED","revision":self.revision,
                   "tool_ids":tuple(sorted(capability.tool_ids))}
        self.registration_receipts.append(receipt)
        return dict(receipt)

    def get(self, capability_id):
        return self._capabilities[capability_id]

REQUIRED = {"scene_id","aliases","capability","catalog","release","guide","context"}

@dataclass(frozen=True)
class AdditiveSource:
    """Trusted format binding; the manifest cannot select a base or grant a Tool."""
    catalog: str
    capability: str


class Publications:
    def __init__(self, published_dir, catalog_dir, runtime, additive_sources=None):
        self.published_dir = Path(published_dir)
        self.catalog_dir = Path(catalog_dir).resolve()
        self.runtime = runtime
        self.additive_sources = MappingProxyType(dict(additive_sources or {}))
        self.active = None
        self.fingerprint = None
        self.last_error = None
        self.publication_receipts = []
        self.refresh()

    def _catalog(self, name):
        if not isinstance(name, str) or Path(name).name != name or not name.endswith(".json"):
            raise ValueError("catalog must be a local JSON basename")
        path = (self.catalog_dir / name).resolve()
        if path.parent != self.catalog_dir:
            raise ValueError("catalog outside publication root")
        return load_catalog(path)

    def _materials(self, manifests):
        """Normalize both registered scene formats into one publication candidate.

        One raw catalog per reference coordinate, not one copy per scene. The
        full snapshot and additive source are separate coordinates even when
        they start from the same base.
        """
        base_cache = {}
        def read(name):
            if name not in base_cache:
                base_cache[name] = self._catalog(name)
            return base_cache[name]

        materials, catalogs, groups = [], {}, {}
        for m in manifests:
            if not isinstance(m, dict):
                raise ValueError("invalid publication shape")
            if set(m) == REQUIRED:
                key = ("full", m["capability"], m["catalog"])
                if key not in catalogs:
                    catalogs[key] = read(m["catalog"])
                materials.append((m, key))
            elif set(m) == SCENE_PATCH_FIELDS:
                source = m["capability"]
                if source not in self.additive_sources:
                    raise ValueError("unregistered additive source")
                groups.setdefault(source, []).append(m)
            else:
                raise ValueError("invalid publication shape")

        for source, patches in groups.items():
            binding = self.additive_sources[source]
            # Runtime registration is required independently of scene publication.
            self.runtime.get(binding.capability)
            raw, scenes, _ = merge_scene_patches(read(binding.catalog), patches, {source})
            key = ("additive", source, binding.catalog, binding.capability)
            catalogs[key] = raw
            # Derive Guide from the active registered relationship; the scene
            # does not get to invent an execution target.
            entries = {}
            for edge in raw["edges"]:
                if edge["relation"] == "entry_guide":
                    entries.setdefault(edge["from"], set()).add(edge["to"])
            for patch in scenes.values():
                scenario = patch["scenario"]
                guides = entries.get(scenario, set())
                if len(guides) != 1:
                    raise ValueError("expected one entry_guide")
                manifest = {"scene_id":patch["scene_id"], "aliases":patch["aliases"],
                            "capability":binding.capability, "catalog":binding.catalog,
                            "release":raw["release"], "guide":next(iter(guides)),
                            "context":{"scenario":scenario}}
                materials.append((manifest, key))
        return materials, catalogs

    def refresh(self):
        try:
            manifests = [json.loads(p.read_text(encoding="utf-8"))
                         for p in sorted(self.published_dir.glob("*.json"))]
            materials, catalogs = self._materials(manifests)
            # Include raw sources once per coordinate; independently include
            # every manifest and registry revision. Old head stays intact on
            # any validation failure.
            fingerprint = hashlib.sha256(json.dumps(
                [self.runtime.revision, materials, sorted(catalogs.items())],
                sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if fingerprint == self.fingerprint:
                self.last_error = None
                return True
            active = {}
            graphs = {}
            for m, key in materials:
                raw = catalogs[key]
                scene_id = m["scene_id"]
                if (not isinstance(scene_id,str) or not scene_id or scene_id in active
                        or not isinstance(m["aliases"],list) or not m["aliases"]
                        or any(not isinstance(a,str) or not a for a in m["aliases"])
                        or len(set(m["aliases"])) != len(m["aliases"])
                        or not isinstance(m["context"],dict) or raw["release"] != m["release"]):
                    raise ValueError("invalid scene identity, aliases or release")
                cap = self.runtime.get(m["capability"])
                if key not in graphs:
                    graphs[key] = Graph(raw, relation_types=cap.relation_types)
                graph = graphs[key]
                # Validate the registered graph against the separately installed runtime.
                dummy = {id_: (lambda c: None) for id_ in cap.tool_ids}
                graph.build_guide(m["guide"],dummy,exception_bindings=cap.exceptions)
                cap.validate_scene(m,graph)
                active[scene_id] = (m,graph)
            self.active,self.fingerprint,self.last_error = active,fingerprint,None
            self.publication_receipts.append({"status":"ACTIVATED","snapshot":fingerprint,
                                               "scene_ids":tuple(sorted(active))})
            return True
        except (OSError,KeyError,TypeError,ValueError,AttributeError) as exc:
            reason = f"{type(exc).__name__}: {exc}"
            if reason != self.last_error:
                self.publication_receipts.append({"status":"REJECTED","retained_snapshot":self.fingerprint,
                                                   "reason_type":type(exc).__name__})
            self.last_error = reason
            if self.active is None:
                raise ValueError("invalid initial publications") from exc
            return False

class UnifiedHost:
    def __init__(self, runtime, publications, capability_grants):
        if publications.runtime is not runtime:
            raise ValueError("different runtime registry")
        self.runtime,self.publications,self.capability_grants = runtime,publications,capability_grants
        self.audit = []

    def dispatch(self, question_id, actor, scene_term, request):
        self.publications.refresh()
        granted = self.capability_grants.get(actor,frozenset())
        matches = [(m,g) for m,g in self.publications.active.values()
                   if scene_term in m["aliases"] and m["capability"] in granted]
        def simple(status, action=None):
            return {"question_id":question_id,"status":status,"next_action":action}
        if not matches:
            self.audit.append({"question_id":question_id,"status":"NOT_AVAILABLE"})
            return simple("NOT_AVAILABLE")
        if len(matches) != 1:
            self.audit.append({"question_id":question_id,"status":"NEEDS_CLARIFICATION"})
            return simple("NEEDS_CLARIFICATION","confirm_scene")
        scene,graph = matches[0]
        return self._dispatch_selected(question_id,actor,request,scene,graph)

    def dispatch_pinned(self, question_id, actor, scene_id, expected_capability, snapshot, request):
        """Trusted composite adapter: exact published child address, same grants.
        If publication changes, stop before invoking another child. Prototype is
        single process; this is not a distributed snapshot transaction.
        """
        self.publications.refresh()
        if self.publications.fingerprint != snapshot:
            status,action="NEEDS_REVIEW","refresh_knowledge"
        else:
            selected=self.publications.active.get(scene_id)
            granted=self.capability_grants.get(actor,frozenset())
            if selected is not None:
                scene,graph=selected
                if scene["capability"]==expected_capability and expected_capability in granted:
                    return self._dispatch_selected(question_id,actor,request,scene,graph)
            status,action="NOT_AVAILABLE",None
        self.audit.append({"question_id":question_id,"status":status})
        return {"question_id":question_id,"status":status,"next_action":action}

    def _dispatch_selected(self, question_id, actor, request, scene, graph):
        cap = self.runtime.get(scene["capability"])
        recorded_trace = ()
        domain_audit = {}
        try:
            session = cap.open_session(question_id,actor,request,scene,graph)
            if not set(session.bindings) <= cap.tool_ids or session.exceptions != cap.exceptions:
                raise ValueError("session differs from approved binding contract")
            guide = graph.build_guide(scene["guide"],session.bindings,exception_bindings=session.exceptions)
            receipt = MainGuide(guide).run(question_id,session.request)
            recorded_trace = receipt.trace
            reply,domain_audit = session.finish(receipt)
            if reply.get("question_id") != question_id or "status" not in reply:
                raise ValueError("invalid receipt")
        except (ValueError,TypeError,KeyError,AttributeError,PermissionError):
            reply = {"question_id":question_id,"status":"GUIDE_EXCEPTION","next_action":"manual_review"}
        self.audit.append({"question_id":question_id,"scene_id":scene["scene_id"],
                           "capability":scene["capability"],"knowledge_release":graph.release,
                           "status":reply["status"],"trace":recorded_trace,"domain":domain_audit})
        return reply

