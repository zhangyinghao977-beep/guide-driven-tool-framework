# Reference-frame and Boolean index scale diagnostic

Synthetic data, not a natural-language retrieval or production database benchmark.
This is a supplementary **row** scale experiment, separate from schema/table-count scaling.

Run `python benchmarks/reference_frames/scale_eval.py --sizes 10000 100000 1000000 5000000`.

The same immutable fact IDs and 38 base posting relations (four axes: opened month, posted month, region, status) serve three reference frames: opened, posted, posted-or-opened fallback. The last is computed as a union of posted-month and the intersection of missing posted date with opened-month. Query uses conjunction, union of authorized regions, and complement only within the authorized known-status universe. SQL independently calculates each answer, including NULL behavior.

| Synthetic rows | Source memberships | SQL exact ID-set checks | Base registrations rewritten on frame switch | 12 derived month bitmaps (median ms) | 12 independent SQL scans/materializations (ms) |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 40,000 | 36/36 | 0 | 0.0056 | 7.95 |
| 100,000 | 400,000 | 36/36 | 0 | 0.0437 | 80.37 |
| 1,000,000 | 4,000,000 | 36/36 | 0 | 0.6822 | 856.55 |
| 5,000,000 | 20,000,000 | 36/36 | 0 | 4.0817 | 4423.85 |

At 5M rows: initial base index build 6.61 s, dense posting payload 23.75 MB (not peak RSS). First month authorized result sets contain 74,470, 64,840, and 74,054 IDs in three frames respectively. Across twelve query scopes, switching opened to posted creates 1,149,898 membership differences (not distinct IDs). All 48 replay checks and 12 projected-month checks pass at each scale. Original source hash and every base posting object are unchanged; an unbounded NOT would admit 2,859,150 out-of-scope IDs in the largest case. Bounded NOT admits none.

This tests reuse of **already registered axes**, not discovering new facts or indexing an unknown field. The 12 independent SQL scans are a simple correctness/materialization comparator, not an optimized database rebuild strategy. Timings exclude source generation and do not imply constant-time query execution, RAG speed, general knowledge-graph performance, or real workload throughput. The dense bitmap representation fits this low-cardinality synthetic fixture; sparse/high-cardinality data may need a different representation. Results should not be confused with schema-scale or table-count performance.

## Separate matched relation matrix experiment

[Symbolic and lossless vector/matrix representations at physical schema scale](RELATION_MATRIX_SCALE.md) compares five encodings of the same relation at four densities. Each density is an independent fixture, not an aggregation of prior tests.
