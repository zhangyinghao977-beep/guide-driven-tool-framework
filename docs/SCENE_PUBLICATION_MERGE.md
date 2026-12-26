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

The old `scenario_registry.Registry` / `Host` entry remains callable as a
compatibility and comparison path. It shares the additive compilation and
query scene validation functions with the generic Host. Removing the old
dispatch entry is a subsequent step, not part of this merge.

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
