"""Legacy scene API: compatibility views, no independent dispatcher or publisher."""
import json
from contextvars import ContextVar
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from knowledge_catalog import load_catalog, merge_scene_patches, SCENE_PATCH_FIELDS
from capability_adapters import query_capability, QUERY_IDS as QUERY_TOOL_IDS
from graph_query import Graph
from query_extensions import EXT_GRANTS, fixture
from unified_host import AdditiveSource, Publications, RuntimeRegistry, UnifiedHost

LEGACY = "library.query.read"
CAPABILITIES = {LEGACY: QUERY_TOOL_IDS}
CAPABILITY_GRANTS = {actor: frozenset({LEGACY}) for actor in EXT_GRANTS}
REQUIRED_FIELDS = SCENE_PATCH_FIELDS


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Registry(Publications):
    retain_source_manifests = True

    def __init__(self, directory, base_path=None):
        self.directory = Path(directory)
        path = Path(base_path or Path(__file__).with_name("query_graph_v3.json"))
        self.base = load_catalog(path)
        self._base_name = path.name
        self._execution = ContextVar("legacy_query_dependencies", default=None)
        runtime = RuntimeRegistry()
        runtime.register(LEGACY, query_capability(self._execution.get))
        super().__init__(self.directory, path.parent, runtime,
                         additive_sources={LEGACY: AdditiveSource(path.name, LEGACY)})

    def _catalog(self, name):
        if name != self._base_name:
            raise ValueError("unknown legacy base catalog")
        return self.base  # Retain the legacy pinned base contract.

    def _materials(self, manifests):
        if any(not isinstance(m, dict) or set(m) != REQUIRED_FIELDS for m in manifests):
            raise ValueError("unknown manifest schema or base version")
        return super()._materials(manifests)

    @cached_property
    def _empty_graph(self):
        return Graph(merge_scene_patches(self.base, [], CAPABILITIES)[0])

    @property
    def graph(self):
        return next(iter(self.active.values()))[1] if self.active else self._empty_graph

    @property
    def scenes(self):
        return {m["scene_id"]:m for m in self.manifests}

    def visible_matches(self, term, actor, capability_grants):
        scenes = self.scenes
        return [scenes[m["scene_id"]] for m,_ in
                self.matching_scenes(term,capability_grants.get(actor,frozenset()))]


class _LegacyGrants:
    def __init__(self, host):
        self.host = host

    def get(self, actor, default):
        host = self.host
        # Legacy discovery required both capability and known domain identity.
        return host.capability_grants.get(actor,default) if actor in host.grants else default


class Host:
    def __init__(self, db, registry, grants=None, capability_grants=None):
        self.db, self.registry = db, registry
        self.grants = EXT_GRANTS if grants is None else grants
        self.capability_grants = CAPABILITY_GRANTS if capability_grants is None else capability_grants
        self.audit = []
        self._host = UnifiedHost(registry.runtime,registry,_LegacyGrants(self))

    def dispatch(self, qid, actor, scenario_term, request):
        # One shared registered Tool; separate trusted DB/grants for each
        # compatibility caller. The context is never supplied by a manifest.
        token = self.registry._execution.set((self.db,self.grants))
        try:
            reply = self._host.dispatch(qid,actor,scenario_term,request)
            record = self._host.audit.pop()
            if record.get("domain"):
                self.audit.append(record["domain"])
            return reply
        finally:
            self.registry._execution.reset(token)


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
