# Execution follow-up: draft, delivery, cache and fresh reads
## 数据查询资料片：执行与历史复用补充（2026-12-31）

Four independent, reproducible synthetic experiments using the existing Tool core. No production records, proprietary documents, generated databases, model weights, or actual company service are included. These do not claim general SQL parsing, natural-language understanding, live authorization, deployed performance, or a second runtime.

**Design principle:** preserve the original request and current approved interpretation; separately verify actual SQL and parameters, then deliver within that request's scope. Internal redundancy is allowed when authorized and useful. A historical SQL draft is not historical truth or authorization. Current source data, knowledge and permissions remain distinct inputs.

**复现 / Reproduce from repository root (Python 3.10+, standard library only):**

```sh
python benchmarks/query_reference_frame/execution_followup/reproduce.py --domains 30
python benchmarks/query_reference_frame/execution_followup/reproduce.py --domains 3000
```

The first command is a smoke test; the second compares deterministic outcomes to the four recorded snapshots, excluding timing. Outputs go to a fresh temporary directory, not over recorded evidence.

## 1. Nested relationship rules / 两层量词与关联
[Source](nested_quantifiers.py) · [Recorded evidence](nested_quantifiers.recorded.json)

3,000 domains, 9,000 physical SQLite tables, 501,000 rows and 6,000 composite foreign keys. On each of six registered quantifier/filter shapes (exists, no match, some non-match; eligible posted child with or without non-NULL code), deterministic relationship construction and six fixed SQL templates each match an independent raw-row oracle 3,000/3,000. The two method runs consume the same data, not independent additive populations.

- Seven deliberately malformed SQL/contract families each rejected 18,000/18,000 before query execution: outer and inner quantifier, missing composite organization key, non-NULL rule, scope, version, required field grant. In separate read-only bypass controls, dropping the composite key changes 12,000/18,000 amounts; the other 6,000 happen to agree. Equality of amounts alone does not verify JOIN grain or predicate placement.
- The original one-level Reader rejects all 3,000 nested NB statements; the experiment uses a closed extension of the existing Reader, not a general parser. A coherent wrong registered rule passes constructor/verification yet produces 3,000/3,000 wrong values; fixed-template behavior under that corruption is not asserted.
- Local median constructor vs template drafting 106.4 vs 14.2 μs, whole measured local path 464.0 vs 370.6 μs. Neither includes natural-language interpretation, actual authorization infrastructure, model/network or template maintenance.

## 2. Delivery boundary / 排名交付与旧稿修订
[Source](ranking_delivery.py) · [Recorded evidence](ranking_delivery.recorded.json)

3,000 physical tables, 79,200 rows, five boundary cases with 600 domains each; fixed 7-row sample checks after scale. Original request admission uses RequestLedger and operations run in MainGuide. Confirmed replacement slots are supplied by the fixture; direct SQL creation and independently patched old SQL agree 3,000/3,000, and unpatched stale SQL rejected 3,000/3,000. This is not proof that an unassisted question ID retrieves full conversation or that arbitrary natural-language correction is reliable.

| Path | Legacy fault model correct | Repaired fixture correct |
|---|---:|---:|
| First query | 3000/3000 | 3000/3000 |
| Reuse template | 1800/3000 | 3000/3000 |
| Recompute on cache miss | 1800/3000 | 3000/3000 |

Each faulty reuse/recompute arm over-delivers in 1,200 cases; repaired fixture 0. The sample exactly reproduces modeled returned/ delivered counts of 5/4, 6/5, 5/5 and corrected 5/4 in all three paths. A stable secondary vendor key defines exactly-N in these examples, not an inclusive business tie rule. 12 incompatible cache/SQL contracts each stop 3,000 times before query; a separate same-key wrong amount control still passes shape checking. Internal consistency does not prove source truth.

**Important distinction:** N+1 is this experiment's chosen continuation-detection strategy, **not an architectural upper bound on internal reads**. The service may intentionally acquire or separately retain more material if authorized and useful. The user's N limits delivery; a template must not mistake a probe count for N. A cache can preserve a separate scoped prefix with its coverage. This repair fixture clips before writing its delivery cache and cannot prove that a future Top-4 request automatically leaves a Top-10 buffer in real deployments. SQL LIMIT bounds result rows, not physical rows scanned.

## 3. Cache applicability and freshness / 缓存的时效与覆盖
[Source](cache_coverage.py) · [Recorded evidence](cache_coverage.recorded.json)

3,000 source tables, 240,000 old / 243,000 current rows; separate 3,000 hot cache tables and 120,000 cached detail rows. 16 distinct cohorts of 3,000 each. The 30-minute policy is configurable, not an empirical production TTL. A request can require a fresh read or tighter age without bypassing independent simulated authorization. Compare narrowly scoped age-only negative control, exact-query cache, coverage-aware reuse with cold materialization, and coverage-aware hot detail.

- Age-only wrong in seven cohorts, each 3,000 (larger ranking without coverage, refund changes, date/month changes, and unauthorized detail reuse context). Exact/coverage/hot methods each 3,000/3,000 correctly handle each cohort, including denial if the whole request is denied.
- Same ranking Top-10 → Top-4 can return from an already materialized prefix, zero source queries. Top-15 with only the incomplete prefix must reread. Complete authorized detail can be locally queried for a narrower refund condition. A different date reference frame or month cannot be inferred complete merely because a column exists. Force-fresh overrides available buffers; 10-, 30-, 60-minute and tighter caller policy fixtures distinguish expiration.
- Correctness evaluated relative to the **permitted delivered snapshot**, not falsely asserting that fresh and cached facts coincide after source changes. All arms re-check current simulated authorization. A local detail cache is an optional capability, not a claim about the existing application.
- Actual local median for Top-10 → Top-4 exact source read 83.9 μs vs prefix reuse 23.8 μs; no initial buffer build cost in hit latency. For expanded Top-15 with full details exact source read 70.4 μs, cold local SQL 228.9 μs, hot local SQL 94.9 μs. Serialized median 219 B prefix vs 1,390 B detail (not RAM); database page allocation 12,849,152 B per source/hot database. Proof of applicability does not establish that reuse is cheaper. Choose path by actual costs, and do not retain unnecessary detail or bypass authorization.

## 4. Fresh reads with historical SQL / 复用查询经验而非历史数值
[Source](live_sql_templates.py) · [Recorded evidence](live_sql_templates.recorded.json)

3,000 physical SQLite tables, 84,000 initial and final rows. Actual INSERT, UPDATE and DELETE each 3,000, with queries after each mutation. Twelve independent scenarios, 3,000 each. Reuse RequestLedger, MainGuide and the actual Reader; the fixture provides already confirmed semantic slots and current grant. Historic log contains SQL text only. Historical numeric result is a separate negative control, not a log retention policy.

- Data unchanged: historical value happens to coincide in 3,000, but no evidence of current read. After each actual mutation, old value wrong 3,000/3,000, while template+fresh read and fresh construction each correct 3,000/3,000.
- New month/authorized company rebind current parameters; unrelated knowledge version change re-verifies unchanged current contract. Net/gross, date role and refund rule changes deliberately lack a compatible registered template, so reconstruct. Unchecked old SQL on live data in each of those three cohorts wrong 3,000/3,000. Wrong historical index (3,000) rejected by independent check and reconstructs correctly. Current denied authorization prevents SQL in 3,000/3,000.
- Timing uses alternating method order and disabled SQLite prepared-statement cache. For insert cohort median whole local path new construction 100.0 μs, historical template 99.7 μs; misindexed fallback 98.8 vs 133.15 μs. Simple deterministic SQL is already cheap. Complex semantic reconstruction savings need separate measurement; do not confuse fresh-read template reuse with result cache hit.

## Shared responsibility and evidence boundaries

- Knowledge owns explicit field/association/rule semantics; the workflow owns request revision, execution and delivery; SQL templates propose artifacts, never grants. Separate semantic applicability, permission, coverage, data freshness, and decision cost. Actual current read is required when requested; configurable age cannot cure wrong query meaning.
- Current confirmed slots, grants, version and cache provenance are trusted fixture inputs. The shared bad-knowledge and wrong-value-cache controls show why open-system correction remains necessary. No actual production IAM, arbitrary SQL, general NLP retrieval (including RAG), distributed transactions, autonomous cache coherence or production performance is claimed.
- No data or engine is added to the core. These four experiments extend the authorized data-query business expansion only. Each scale, denominator, and recorded timing belongs to its own experiment; do not add them together as one population or compare with unrelated timings.
