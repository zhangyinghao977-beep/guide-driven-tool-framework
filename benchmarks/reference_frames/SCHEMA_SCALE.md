# Physical database schema scaling

This is the table-count experiment requested after the separate row-scale
reference-frame diagnostic. It creates actual in-memory SQLite tables with
foreign keys and synthetic business records, not merely a list of names.

Run: `python benchmarks/reference_frames/schema_scale.py --domains 10 100 1000 3000 --queries 300`.

## Method

- Each independent domain has order, line and customer tables, six fields each,
  two actual foreign keys, and 65 data records. Identical semantic names recur
  across domains; both line and order expose an amount. Table scope, field
  meaning, role and physical identity must all agree.
- Ingest physical schema via SQLite schema and PRAGMA inspection, validate
  registered field names and foreign keys against the actual database, create
  field records and a shared inverted symbol index; relations point to actual
  physical keys. Business meanings and roles are explicit registrations,
  not inferred automatically from unknown databases.
- Compare one pass through the complete field registry (all requested roles
  resolved together) against the intersection of scope, role and meaning
  postings. Both compile and execute the same three-table SQL, with a fixed
  active-order predicate and region filter, switching between opened and posted
  month references. Compare actual values independently against arithmetic over
  the generated fixtures, not just against each other. Refuse absent scope.
- 300 deterministic randomized requests per scale, alternating execution order
  of each arm to reduce cache bias, plus 48 reference-frame checks per scale.
  Timings use medians and P95 of in-process wall clock; SQLite statement cache
  enabled and shared by both arms. No production network or model inference.

## Results

| Physical tables | Registered fields | Foreign keys | Exact requests | Schema verification/registration (s) | Index build (s) |
|---:|---:|---:|---:|---:|---:|
| 30 | 180 | 20 | 300/300 | 0.0005 | 0.0004 |
| 300 | 1,800 | 200 | 300/300 | 0.0069 | 0.0049 |
| 3,000 | 18,000 | 2,000 | 300/300 | 0.0693 | 0.0521 |
| 9,000 | 54,000 | 6,000 | 300/300 | 0.2205 | 0.0583 |

| Tables | Linear resolution median / P95 (ms) | Symbol index resolution median / P95 (ms) | Linear + SQL median / P95 (ms) | Index + SQL median / P95 (ms) |
|---:|---:|---:|---:|---:|
| 30 | 0.00879 / 0.02926 | 0.00396 / 0.00602 | 0.01486 / 0.04785 | 0.00990 / 0.04395 |
| 300 | 0.06604 / 0.14297 | 0.00501 / 0.00767 | 0.07622 / 0.16630 | 0.01209 / 0.06411 |
| 3,000 | 0.67279 / 0.98321 | 0.00944 / 0.01302 | 0.73133 / 1.10153 | 0.04131 / 0.12450 |
| 9,000 | 2.09637 / 2.70386 | 0.01047 / 0.01348 | 2.18009 / 2.82032 | 0.04818 / 0.16353 |

At 9,000 tables: 195,000 synthetic rows, 216,000 field posting memberships,
12,018 posting keys; physical DDL and data insertion took 5.0745 s.
All 1,200 randomized checks and 192 reference-frame checks pass; each number
is a result from the executed SQL and independent fixture arithmetic.
The 9,000-table median field selection is about 200x faster than the linear
baseline; full local execution including resolution is about 45x faster.
Switching between two pre-registered date fields does not rebuild the index.

## Interpretation and limits

This isolates growth in the number of registered physical tables and fields
while each query remains scoped to its three-table business domain.
A narrowly scoped posting is small even as global vocabulary repeats.
It is not evidence that all queries have constant cost. The schema consists
of repeated three-table patterns, not 9,000 heterogeneous table definitions;
the joins are explicit and fixed to a validated two-edge path, not arbitrary
join-path inference. Semantic annotations, guide logic, access policy,
durable persistence, ingestion of unknown schemas and many-row SQL query
planning are outside this comparison. The linear catalog scan is a transparent
baseline, not a claim about the performance of existing database indexes,
enterprise semantic layers, or a neural RAG system.
