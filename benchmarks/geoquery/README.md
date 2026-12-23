# GeoQuery public-data diagnostic, 2026-12-22

This is an external diagnostic of the framework's **registered template reuse and
unknown/ambiguous outcome handling**, not a trained text-to-SQL model, a complete
public benchmark submission, a comparison with RAG, or an official accuracy score.

## Data and reproduction

- Public source: [text2sql-data, version 4](https://github.com/jkkummerfeld/text2sql-data/tree/5050bad2309a93636ea4788d3660c9202bf11e0e),
  Geography corpus, [format and evaluation splits](https://github.com/jkkummerfeld/text2sql-data/blob/5050bad2309a93636ea4788d3660c9202bf11e0e/data/README.md).
- Exact upstream revision: `5050bad2309a93636ea4788d3660c9202bf11e0e`.
- `geography.json` SHA-256: `b20ad8ed357029c9efa49aa64434729f624591850f66b1137cabcc0e45273c1b`.
- `geography-db.added-in-2020.sqlite` SHA-256: `98955372123cd9a8e761b00c2c67fbf221f1b8699927add538b53154c702dd3c`.
- The upstream SQLite conversion is described by its authors as untested.
  No data files, source examples, or raw result rows are redistributed here.

Obtain the two files from the upstream repository, respecting its data terms. From
the root of this repository:

```bash
python3 benchmarks/geoquery/geoquery_eval.py --questions /path/to/geography.json --db /path/to/geography-db.added-in-2020.sqlite
python3 benchmarks/geoquery/geoquery_derivative.py --questions /path/to/geography.json --db /path/to/geography-db.added-in-2020.sqlite
```

The first script registers only the intersection of the upstream query-train and
question-train splits. Known value domains come from the public database and
training annotations. It reconstructs each test question's utterance from the
provided variable substitutions, then passes **only the resulting text** to the
runtime. Test reference SQL and entity labels are excluded from the prediction
call. SQL templates come from training records, as explicitly registered
knowledge, not from model-generated SQL. SQL is executed through a read-only
SQLite connection with constrained authorization and parameter binding. Gold SQL
is evaluated separately after predictions. Result comparison is an order-insensitive
multiset on this one database snapshot, not official test-suite accuracy.

## First-pass result

331 training questions were eligible, 330 successfully registered across 113
training query records (one unsupported training record excluded).

| Upstream query split | Test questions | Confirmed | Needs knowledge | Result match | Mismatch | Reference not executable by evaluator |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Train query | 170 | 55 | 115 | 55 | 0 | 0 |
| Dev query | 47 | 0 | 47 | 0 | 0 | 2 |
| Test query | 62 | 1 | 61 | 0 | 1 | 0 |
| Total | 279 | 56 | 223 | 55 | 1 | 2 |

Confirmed coverage: 56/279 (20.07%). Result matches across all test questions:
55/279 (19.71%). Among answered questions with executable references: 55/56
(98.21%). All 56 answered items had executable references. Two reference-side
execution failures were retained in the denominator and not attributed to the
framework as answer failures. This result shows the **limited coverage of
registered symbolic templates**, not a competitive text-to-SQL system. The 55
matches were all from query-train groups; no held-out query group was answered
correctly by this limited method.

The single incorrect confirmed result involved Washington: the dataset's
reference was state population while a registered training template resolved the
name to a city. The values are from the historic dataset, not current population.
A unique *matched template* was not proof of a unique intended entity.

## Separate post-hoc derived scenario

After identifying the above error, an independent, manually authored state
population rule is added from the public schema. This is **not** additional
blind-test tuning or a revised test score. The old catalog objects remain intact.
The same UnifiedHost instance is used throughout, with only knowledge publication
changes:

| Step | Observation |
| --- | --- |
| Original broad Washington query | City result confirmed, incorrect relative to the state reference |
| Explicit city query | City result confirmed |
| New catalog written before scene manifest | Previous working snapshot retained |
| New scene manifest activated, broad Washington query | NEEDS_CLARIFICATION, no answer rows |
| Explicit state / explicit city | Both independently checked, both correct |
| Unambiguous other state | Correct |
| Caller without the capability grant | NOT_AVAILABLE |

The two distinct population results were verified against independent read-only
queries. Old execution records refer to the old release; the new result refers
to the new release. This illustrates a useful possibility: adding true knowledge
can turn an apparently answerable question into a legitimate clarification.
It does not establish learning of unseen relations, the general adequacy of the
permission system, database completeness, production performance, or automatic
knowledge formation. The immutable long-term audit ledger remains future work.

## Separate controlled layer diagnostic

See [Guide / knowledge / Tool factorial experiment](LAYER_FACTORIAL.md). It
replays the existing questions under deliberate injected faults and uses a
separate derived state-table cohort. No new blind-test score is claimed.

## Separate registered-path recovery diagnostic

See [Diagnosis versus actual recovery](PATH_RECOVERY.md) for 22 controlled
conditions on the same public database, including shared-source failure and
a successful status with an incorrect value. This is a separate derived
structured-query cohort, not an increase in the original benchmark score.

## Separate dependency-cover diagnostic

[Minimum complete redundancy cover](DEPENDENCY_COVER.md) separates eligible
path filtering from minimum subset selection under a declared fault domain.
Public-data replay uses two identical source-file copies, with shared upstream
and SQLite dependencies explicitly retained.

## Separate candidate-intent retrieval diagnostic

[Candidate enumeration versus data delivery](CANDIDATE_INTENT.md) compares
real MiniLM retrieval against exact symbolic candidate sets under the same
scopes, with separate count and data-query outcomes. Uses only this round's
183 scoped inputs, not cumulative historical tests.

## Attribution

- Catherine Finegan-Dollak et al. (2018), [Improving Text-to-SQL Evaluation Methodology](https://aclanthology.org/P18-1033/).
- John M. Zelle and Raymond J. Mooney (1996), Learning to Parse Database Queries Using Inductive Logic Programming.
- Srinivasan Iyer et al. (2017), [Learning a Neural Semantic Parser from User Feedback](https://aclanthology.org/P17-1089/).
