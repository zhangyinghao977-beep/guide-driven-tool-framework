# Semantic bitmap table constraints: minimum complete candidates

A derived bitmap graph is attached to the existing authoritative Graph release.
It is distinct from [binary identity addressing](VECTOR_COMPARISON.md).
The symbol index finds the corresponding posting graph; the posting graphs
constrain each other. A field's physical name and explicitly registered
semantic symbols project via its `belongs_to` edge to the owning table.
All Boolean operations share the release-local ID universe.

For one table role, minimum-complete means **all and only** the registered
tables satisfying the supplied known predicates and reference scope; no
similarity ranking cutoff. This is not a claim to solve unrestricted global
minimum join cover / query optimization or to infer missing business semantics.

## Runtime integration

- `prototype/bitmap_graph.py`: immutable derived posting maps, typed
  aliases and scenario-allowed sets, table-symbol projections, AND/OR/NOT with
  a supplied table scope. Unknown symbols raise, including under NOT;
  a known but out-of-scope symbol denotes an empty intersection.
- `prototype/graph_query.py`: actual Prepare matches metric/dimension
  using bitmap intersections. Optional `table_constraints` applies to the
  candidate **metric-owner** role. The original exact matching/clarification
  behavior remains for requests without this constraint. Inspect recomputes
  candidate selections independently; the plan still resolves its full
  mandatory field/predicate/JOIN closure. Table owners projected from those
  fields must match the authoritative dependency closure.
- Scope is the scenario-defined candidate scope, not a grant to data.
  Candidate sets are internal, never returned as authorization or exposed to
  untrusted callers. Existing field grants, blacklists/required predicates,
  independent server-side validation and execution checks still apply.
- A constraint on the metric owner must not be incorrectly applied to every
  JOIN participant. Two separately valid metric meanings on the same owner
  remain ambiguous. New publication produces a new bitmap reference; the
  prior graph and original source remain unchanged (in-memory prototype).
- The generic table-set API is for internal reference scopes; it is not a
  public schema-inspection permission API. Unknown expressions result in
  clarification rather than expanding the scope.

Example: `{"op":"and","args":[{"symbol":"book_id"},{"op":"not","arg":{"symbol":"category"}}]}`
selects the loan rather than the book table in the original synthetic fixture.
If grouping by category, the actual SQL still joins the book table as a
required dependency. A second synthetic metric on a separate owner is
disambiguated by the positive category constraint and executed; unauthorized
execution remains denied.

## Regression and scale diagnostic

Run:
```
cd prototype && python -m unittest discover -s . -p 'test_*.py'
# from repo root:
python benchmarks/reference_frames/table_constraints_scale.py
```

121 tests passed (112 existing + 9 new). The scale diagnostic uses the
same physical SQLite table families as [schema scale](SCHEMA_SCALE.md), with
registered meanings projected via actual field ownership. At each scale
(30, 300, 3,000, 9,000 tables), eight complete candidate-set checks matched
an independent Python predicate over physical field registrations (32/32).
No truncation or reranking. At maximum size 54,000 fields:

| Constraints | Complete tables | Bitmap only median ms | Bitmap + enumerate median ms | Linear table scan median ms |
|---|---:|---:|---:|---:|
| amount | 6,000 | 0.00475 | 0.93394 | 1.24877 |
| amount AND tax | 3,000 | 0.00575 | 0.67435 | 1.46349 |
| amount AND opened_month | 3,000 | 0.00847 | 0.66286 | 1.28827 |
| amount AND NOT tax | 3,000 | 0.00900 | 0.67049 | 1.60987 |
| amount OR region | 9,000 | 0.00565 | 1.57538 | 1.41131 |
| amount AND region | 0 | 0.00628 | 0.00672 | 1.27192 |
| amount AND (tax OR opened_month) | 6,000 | 0.00940 | 0.96853 | 1.41707 |

Within one explicit business domain, amount AND tax returns exactly one line
table. Build of graph plus symbolic bitmap index at 9,000 tables:
1.5127 s, excluding physical DB creation and semantic registration.
Mask operations use a prebuilt scope and median of 20 repetitions; complete
output decoding is reported separately. Enumerating 9,000 output IDs costs
real time and can be slower than scanning. Keep sets as bitmaps while applying
additional constraints, then decode only the surviving candidates. This is
an intentionally homogeneous synthetic schema, not a general SQL planner,
real-world field synonym parser, secure multi-tenant metadata endpoint or
production latency guarantee.

## Next extension

Distinguish the query's anchor-table role from other required table roles,
and then extend registered multi-role JOIN path constraints (direction,
cardinality and predicates) without confusing same-table intersection with
cross-table dependencies. Test two equally valid relationship paths and ask
for the missing constraint rather than choosing by similarity.
