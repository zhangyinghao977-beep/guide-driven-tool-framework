# Scene publication merge / 场景发布归并

2026-12-26 · Synthetic research prototype

## Responsibility, not file format

```mermaid
flowchart LR
  A[Full scene manifest] --> N[Normalize publication]
  B[Additive scene manifest] --> M[Shared knowledge merge]
  C[Explicit source binding] --> M
  K[Registered base catalog] --> M
  M --> N
  N --> V[Combined validation and atomic in-memory activation]
  V --> H[Unified Host]
  T[Installed Tool contract] --> V
  G[Caller capability and field grants] --> H
  H --> R[Guide execution and receipt]
```

The old scene manifest is intentionally unchanged. Its `base_release`,
`scenario`, objects, edges and source capability are interpreted only after a
trusted application explicitly registers their format binding:

```python
Publications(directory, catalog_root, runtime, additive_sources={
    "library.query.read": AdditiveSource("query_graph_v3.json", "library.query")
})
```

This binds an input vocabulary to a registered base and installed capability.
It does **not** grant a caller access or authorize a business user to publish
arbitrary executable code. An unconfigured source or mismatched base revision
is rejected. The additive source mapping is fixed for this Publications
instance; it is not a credential or runtime authorization store.

Full-catalog and additive scenes share publication activation, capability
contract validation, selection, execution and receipts. They retain separate
reference coordinates: changing a patch does not silently rewrite the original
full catalog. All patches in a single configured source are combined before
validation, with a single graph for that group; each may add outgoing relations
only from its own new objects. The shared knowledge merge rejects duplicate
object IDs, existing-object rewiring, duplicate scenario IDs and version
mismatches. The normal registry and field grant boundary still applies. Alias
ambiguity is a clarification, not a priority rule.

At the initial merge (`a1c73b0`), the old `scenario_registry.Registry` /
`Host` entry remained callable as an independent comparison path. It shared
compilation and validation functions with the new Host. That original comparison
remains at the pinned commit. The compatibility consolidation below replaces
the live duplicate publisher and dispatcher.

## Independent regression results

Original baseline: `cb84faefaf8f050328041807f0ab6180791c7923`.
No employer material, production network or identity system is used.

- Same running Host: full monthly query returns 3; new north-return scene is
  unavailable before publishing the existing delta, then returns 1; the
  original query remains 3, document routing and independently registered
  carton Tool still function.
- **432-case matched query matrix**: three scenes, six metric terms, three
  dimensions, four actors, two months. Replayed the old Host at the pinned
  baseline and the merged Host with the same fictional fixture and grants.
  All public receipts, result rows and SQL/no-SQL indications are identical:
  70 confirmed (70 SQL executions), 108 unavailable, 32 denied, 222 need
  clarification. No cumulative counting across versions. The committed
  regression repeats the comparison against the retained legacy path.
- **3,000-scene scale check**: 3,000 additive scene declarations (6,000 new
  knowledge objects, 27,000 new explicit relations) all validate, share one
  graph and preserve every base object. After full validation, five distributed
  sample scenes produce the expected one-row result; the original full query
  remains unchanged. This is publication/scene scale, not physical database
  table scale or a timing benchmark.
- Wrong base, no binding, duplicate identity, illegal rewrite, conflicting
  mandatory predicates and missing executable binding reject activation and
  retain the prior snapshot. Missing or revoked grants deny execution.
  An incomplete Guide cannot fabricate a successful query. Stale pinned
  references stop before execution after an accepted publication.

Replay from the repository root:

```bash
python prototype/demo_unified.py
python -m unittest discover -s prototype -p 'test_*.py' -q
GUIDE_SCENE_SCALE=3000 python -m unittest discover -s prototype -p 'test_additive_publication.py' -q
```

The last command uses POSIX-shell syntax; on Windows PowerShell set
`$env:GUIDE_SCENE_SCALE="3000"` before running unittest. CI uses a small 30-scene
fixture and the full 432-case matched matrix.

This merge does not claim arbitrary domain knowledge compatibility, durable
multi-writer publication, actual authentication or performance superiority.
The Host still scans and validates publication materials synchronously on
refresh; a hot indexed publication strategy is a separate optimization.


## Compatibility consolidation / 职责减法

After the initial merge, `Registry` delegates publication to `Publications`
and `Host.dispatch` delegates execution to `UnifiedHost`; both use one
registered query-session adapter. The original additive-only vocabulary,
pinned base, old-call signatures, raw-manifest view, empty base-graph view
and domain audit projection remain available. The old independent publisher
and dispatcher are preserved in Git history, not in the active implementation.

A compatibility caller may supply a different trusted database and field
grants while sharing the Registry. The per-dispatch binding is scoped using a
ContextVar and reset on success or exception. It is not selected by a scene
manifest. A caller missing the domain identity still receives NOT_AVAILABLE.
The legacy domain audit remains the sole retained legacy audit; the internal
generic envelope is projected rather than retained twice. The generic
publisher retains original manifests only where the compatibility view needs
them. Entry-guide lookup uses the existing Graph relation index, not a second
raw-edge index. Independent Inspect, Verify and the final execution guard
remain unchanged.

Against the pre-consolidation revision
[`a1c73b0`](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/tree/a1c73b0ec979e1842264cef921ac56c454f0c4e9):

- Replayed the same 432-case matrix through the original legacy API and the
  compatibility API. **Identical public receipts and complete domain audits**,
  including SQL, trace and knowledge release; 70 executed and all other
  requests did not execute SQL. Internal publication fingerprints belong to
  the new unified publisher (not promised as cross-version tokens).
- Both current full/additive Host and legacy compatibility API validate
  3,000 additive scene declarations and share a single graph per additive
  group. The five distributed runtime samples and the original monthly query
  match. This is scene-count scale, not physical-table or latency comparison.
- Separate trusted database fixtures produce 3 versus 4 results under the
  same registry; a narrower grant denies without affecting the other Host.
  Exceptions reset the execution context; empty and pinned-base behavior
  and previous core regressions are maintained.

The active duplicate publication/dispatch paths go from two to one. Keeping
the old externally callable interface requires a small compatibility layer:
the three affected non-test Python files total 16 additional lines, so this is
a reduction of repeated responsibilities, **not** a claim of net source-line
reduction. Future optimizations should preserve the externally observable
contract and do not need to compress independent checks into one.
