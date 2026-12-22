# Matched-information retrieval comparison

Follow-up to [heterogeneous publication and lexical comparison](HETEROGENEOUS_REUSE.md).
The purpose is to compare representations without giving one arm a better
reference scope or extra registered knowledge. The symbol set, lexical corpus
and dense vector corpus are derived from the same release.

## Design

- Seven actual synthetic heterogeneous SQLite layouts, 63 field definitions
  (nine in each domain). The field owners, physical names, meanings and
  aliases are taken from one knowledge graph. Candidate scope is the same
  nine fields for all methods.
- The same query phrase is given to exact symbolic alias intersection, BM25
  and the pinned quantized MiniLM encoder. Each document includes the same
  physical table, field, semantic tags and registered aliases. The symbol
  index uses the exact alias registration and same scope, not test target IDs.
  BM25 and dense similarity rank within the same scope. No model parses the
  scope or permissions. Top-5 is the common maximum candidate budget; the
  symbolic arm does not pad its complete exact set with irrelevant candidates.
- 16 authored questions per domain: nine uniquely registered meanings, two
  registered ambiguous aliases (amount/status), four previously unregistered
  paraphrases of actual concepts, and one negative (employee salary).
  Ground truth is specified separately for evaluation. These are 112
  synthetic questions, not a large independent natural-language benchmark.
- Apply identical verification after retrieval. Unknown alias ⇒ NEEDS_KNOWLEDGE,
  multiple authoritative meanings ⇒ NEEDS_CLARIFICATION, uniquely verified
  field present in retrieved candidates ⇒ VERIFIED_CANDIDATE; missing required
  candidate ⇒ RETRIEVAL_INCOMPLETE. This verifier uses the full exact
  registration, so a ranking cannot silently truncate ambiguity. It is not
  execution, permission approval or independent evidence that a proposed
  paraphrase is semantically correct.
- Publish four new aliases per domain by constructing a new snapshot from
  a copy, share the additions with all three arms, then rerun the same
  112 questions. Assert old source projection unchanged, and unchanged
  registration sets for all other questions. This is a controlled amendment,
  not a held-out learning claim.

Run `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 python benchmarks/reference_frames/fair_retrieval.py --model model`.
Reuse the pinned quantized model files, dependency setup and hashes in
[VECTOR_COMPARISON.md](VECTOR_COMPARISON.md). Omitting --model runs symbol
and BM25 only (numpy still imported). Actual run used model SHA256
afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1.

## Before new alias registration

| Category | Symbol exact / top 5 | BM25 top-1 / top-5 | MiniLM top-1 / top-5 |
|---|---:|---:|---:|
| 63 unique registered | 63/63 | 63 / 63 | 63 / 63 |
| 14 registered ambiguous (complete set at top 5) | 14/14 | 14/14 | 14/14 |
| 28 withheld paraphrases | 0/28 | 1 / 1 | 9 / 27 |

The dense top-3 complete hit count on withheld paraphrases is 22/28.
For the 63 known unique requests, raw candidate totals are 63 symbolic,
135 BM25 and 315 MiniLM. For the 14 ambiguous requests they are 28,
28 and 70. For the 28 withheld requests they are 0, 30 and 140.
The negative queries produce 0, 0 and 35 raw candidates respectively.
Thus a neural ranker can suggest useful candidates for unregistered
phrasing, but also candidates for irrelevant queries.

With the common verification gate, all three arms verify 63 unique field
candidates, preserve all 14 ambiguities, return NEEDS_KNOWLEDGE for 35
unregistered/negative requests, and have zero wrong verified candidates.
The gate is deliberately identical, not a claim that each retrieval
method intrinsically knows when to abstain.

## After identical alias registration

All three recover 28/28 previously withheld field meanings at top 1 and
top 5. All 63 original unique results and 14 ambiguities remain correct.
Seven negatives remain NEEDS_KNOWLEDGE. Each method now verifies 91
candidates, preserves 14 ambiguities and rejects seven unknowns, zero
wrong verified candidates. The old graph is unchanged. The candidate
counts differ even though verification states are equal.

## Timing (small fixture; not an end-to-end comparison)

| Phase | Symbol build ms | BM25 build ms | Dense encoding ms | Symbol lookup ms | BM25 lookup ms | Dense lookup ms | Query embedding ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Base | 0.2333 | 1.3666 | 209.3345 | 0.00510 | 0.01972 | 0.03508 | 1.25903 |
| After patch | 0.2824 | 1.6191 | 133.9357 | 0.00549 | 0.02082 | 0.03579 | 1.24258 |

Full in-memory builds measured here, not optimized incremental updates.
Timing excludes human alias registration, schema creation, model loading,
business rule validation, and SQL. Timings may vary with machine load and
warmup. There is no proof of a universal ordering across representations.

## Conclusion

With known symbols, identical scope and identical definitions, all retrieval
arms recover the fixture's known field targets. The symbolic index returns
the exact complete set without padding. Dense similarity has a distinct
useful role: propose candidates for unregistered expressions, not assert
truth. Once a proposed alias has been confirmed and registered, every
representation benefits. This supports testing representation and constraint
handling on equal terms; it does not establish general mathematical identity
of symbolic and connectionist reasoning, arbitrary natural-language
understanding, or production workload performance.
