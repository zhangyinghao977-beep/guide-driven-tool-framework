# Heterogeneous new-scenario reuse and BM25 control

These are synthetic follow-up tests to the [semantic bitmap integration](TABLE_CONSTRAINTS.md)
and the [neural retrieval comparison](VECTOR_COMPARISON.md). They exercise
different aspects: publication reuse through the existing Host; heterogeneous
physical schema with direct registered relationship addresses; and lexical
retrieval as a control for the original homogeneous scale experiment.

## A. New relation in an existing running Host

`prototype/fixtures/inactive_returns.json` is a test-only additive manifest,
not automatically installed in the default published-scenario directory.
`test_relation_reuse.py` loads it into a temporary registry.

The new scenario uses the same request term "归还笔数" as the original but
selects returns for inactive book titles. Its new four registered objects
are scenario, metric, JOIN relation, and ON predicate. All existing table,
field, month/branch/return rules, dimension, Guide and executable tool
references are reused. The new JOIN points to the already registered
loans.book_id and books.book_id field IDs, with a new `active=0` predicate.
The earlier active-book JOIN remains unchanged.

Observed in the same running Host:

| Step | New scene | Old scene |
|---|---|---|
| Before publication | NOT_AVAILABLE | total 3 |
| Publish additive manifest | DENIED until the new metric is separately granted | total 3 |
| Independent explicit synthetic grant | CONFIRMED, total 1 | total 3 |
| Add conflicting active=1 condition to new relation | candidate publication rejected; previous new scene still 1 | total 3 |
| Withdraw new scene | NOT_AVAILABLE | total 3 |

The result 1 is verified by independent SQL. The former category-grouped
results and dependency references also remain unchanged. Existing source
object/edge definitions remain equal; the new manifest contains no new table,
field, Guide or tool definitions. A restricted actor stays denied. Three
unit tests cover reuse, conflict and withdrawal. Registry publication still
constructs a new in-memory snapshot, so this is logical reference reuse
and isolation, not a claim that the current prototype performs zero physical
memory copying or incremental rebuild on publication.

## B. Heterogeneous physical field definitions

`prototype/test_heterogeneous_schema.py` creates seven synthetic SQLite
domains using actual different table and column names. For example
net/amount/price/net_fee/billable/paid_value/ext_value share the registered
line-amount meaning; itemname/description/category/fee_type/service_class/
benefit_type/item_description share a registered item-category role in this
fixture, while the header gross-total field is a different amount role.
Approval uses different source fields and codes. Two same-named `status`
fields in a domain are intentionally different meanings (approval vs quality).

A query first constrains the table candidate set (amount AND item_category),
then directly reads the selected table's registered JOIN address and predicate,
uses actual physical foreign keys validated against SQLite, and performs a
parameterized SUM query with period/category/approval constraints. It preserves
both original tables as required dependencies instead of applying same-table
intersection to the unrelated JOIN role.

- Six layouts × five periods × two category values = 60 distinct cases.
- Append a seventh layout and test 70 distinct cases on the new snapshot.
- Also replay all 60 old cases on the old snapshot in the same extension test.
- All 190 SQL executions across both unit tests match independent fixture
  arithmetic. Same-name ambiguity remains two candidates until the role is
  constrained; unknown synonyms are not silently matched.
- The previous graph remains unmodified. No global JOIN index/search is built.

This is a small test adapter using explicitly registered semantics and JOIN
addresses, not a general automatic heterogeneous-schema parser or production
compiler. In the reuse test above the existing registered Guide runtime is
exercised separately.

## C. BM25 lexical control, same canonical schema queries

Run `python benchmarks/reference_frames/bm25_scale.py --domains 10 100 1000 3000 --queries 150`.
The script uses the exact same physical schema, field document wording and
deterministically sampled canonical (scope, role, meaning) requests as
vector_scale.py (seed 42). Standard BM25 scoring uses k1=1.5, b=0.75 and
positive IDF; tokenize with a simple case-insensitive alphanumeric tokenizer
that preserves exact domain identifiers and splits underscore-delimited
physical names. Global search accumulates matching term postings and ranks
by score with deterministic ID tie-breaking; the scoped variant directly
scores the 18 permitted documents from the same index and same IDF.
No neural model, no text generation, no external package.

| Physical tables | Fields | BM25 global top-1/top-5 | BM25 scoped top-1/top-5 | Symbol top-1/top-5 |
|---:|---:|---:|---:|---:|
| 30 | 180 | 150/150 | 150/150 | 150/150 |
| 300 | 1,800 | 150/150 | 150/150 | 150/150 |
| 3,000 | 18,000 | 150/150 | 150/150 | 150/150 |
| 9,000 | 54,000 | 150/150 | 150/150 | 150/150 |

Each cell shows top-1 hits / top-5 hits out of 150 requests.

| Tables | BM25 construction (s) | Global retrieval median (ms) | Scoped retrieval median (ms) | Symbol median (ms) |
|---:|---:|---:|---:|---:|
| 30 | 0.0028 | 0.09600 | 0.02452 | 0.00107 |
| 300 | 0.0304 | 0.88459 | 0.03413 | 0.00237 |
| 3,000 | 0.2998 | 9.64620 | 0.05339 | 0.00532 |
| 9,000 | 0.9108 | 33.90710 | 0.08147 | 0.00686 |

The crucial counterexample: on these exact known identifiers, BM25 achieves
600/600 correct top-1 retrievals without a scope filter. The earlier
small dense model's global top-5 was 9/150 at 9,000 tables. Thus the dense
model's failure is *not* evidence that all lexical, hybrid or RAG systems
fail on this schema. This BM25 implementation is a transparent Python
baseline, not an optimized search service. Optimized engines can avoid
enumerating every common posting; no latency superiority over all such
systems follows. Matching canonical IDs is easier than natural-language
interpretation; both symbol and BM25 receive known scope/role/meaning.
This test does not establish performance on unknown, unregistered synonyms
or production data. Report timings separately from the deterministic results.

## Regression

`cd prototype && python -m unittest discover -s . -p 'test_*.py' -q`

126 tests pass (121 previous + 5 new). No license, account settings or
private business materials are changed. All new fixtures are synthetic.
