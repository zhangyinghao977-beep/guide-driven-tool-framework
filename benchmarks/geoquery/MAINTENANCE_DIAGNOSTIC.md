# GeoQuery symbolic index maintenance diagnostic

This experiment keeps the source corpus and tag vocabulary fixed, using the same
113 registered templates and 248 aliases as the previous
[retrieval diagnostic](INDEX_DIAGNOSTIC.md). No test answer is used to choose
what knowledge to append or which alias to withdraw. It compares identical
symbolic ranking algorithms and output states, not neural RAG performance.

## Method

1. Open a working index containing the first 90 registered query records, in
   stable upstream-record order (225 aliases). Keep the other 23 records (23
   aliases) as the incoming batch.
2. Compare adding only these records to the working inverted index with
   rebuilding all 113 records from the same published catalog. Both paths use
   the same concrete entity dictionary, typed tag definitions, and ranking.
3. Withdraw one alias from the published projection of the largest alias group,
   leaving its source object and earlier projection unchanged. Compare the
   incremental removal with a full rebuild of the updated projection.
4. As a positive control, independently withdraw the first singleton alias by
   upstream order. This causes actual candidate changes.
5. Run all 279 held-out utterances through both final projections, comparing
   complete ranked template lists and scores. Count possible affected queries
   by the intersection of changed posting keys and each query's retrieval keys.

Source catalog fingerprint:
`11b35d9af581fc39ff3b8487d0f6ce06fce8b72fa747d467d4a9844d9fbcaf6c`.
The prototype's index is in memory; withdrawal modifies the active projection
only. The original catalog and old index are verified unchanged, with the patch
record referring to the old source fingerprint.

## Results

| Change | Full rebuild: encoded aliases | Full rebuild: posting insertions | Incremental work | Complete rankings identical |
| --- | ---: | ---: | --- | ---: |
| Add 23 templates | 248 | 1,619 | Encode 23 aliases, insert 202 postings | 279/279 |
| Withdraw a redundant alias | 247 | 1,616 | Delete 1 active alias and 3 postings | 279/279 |
| Withdraw singleton alias (positive control) | 247 | 1,612 | Delete 1 active alias and 7 postings | 279/279 |

Batch addition reduces alias encoding by 90.7% and posting insertion by 87.5%
in this fixture. The complete incrementally updated index also matches the
prior full symbolic index's rankings.

| Change | Potentially affected queries | Actual ranking changes | Unrelated unchanged queries | Changes outside dependency footprint |
| --- | ---: | ---: | ---: | ---: |
| Add 23 templates | 275 | 211 | 4 | 0 |
| Withdraw redundant alias | 156 | 0 | 123 | 0 |
| Withdraw singleton alias | 194 | 20 | 85 | 0 |

The redundant-alias case proves the active index changed, not that quality
improved. The singleton control tests a material result change and proves that
the complete recomputation and incremental update still agree.

A shared definition can have a broad footprint. For example, the existing
population attribute tag (textual or schema-derived posting) touches 83 alias
rows across 40 templates. That is its current known-reference footprint; a
change to meaning or segmentation could also introduce new dependencies, so it
is not a universal upper bound on maintenance.

### Scope of efficiency

Median of 20 local in-memory repetitions with the same prebuilt entity
dictionary, excluding source ingestion, persistence, and prior-index setup:

- Batch addition: approximately 52.83 ms full view rebuild vs 4.93 ms incremental.
- Alias withdrawal: approximately 57.09 ms full view rebuild vs 0.011 ms local
  removal.

Timing is illustrative for this small corpus and machine; repeat values vary.
The deterministic operation counts and equal rankings are the stronger result.
This does not include disk IO, distribution, human review, correction discovery,
or comparison to incremental vectors. It does not establish a production speedup.

During the development check we also found that probing a missing key in a
`defaultdict` can materialize an empty posting. The maintenance index uses a
lookup that does not create records for misses; reads must not silently register
new knowledge. The previous retrieval rankings are not changed by this correction.

## Reproduce

Use the same public revision and checksums in [README.md](README.md).

```bash
python3 benchmarks/geoquery/geoquery_maintenance.py --questions /path/to/geography.json --db /path/to/geography-db.added-in-2020.sqlite
```

The output includes the explicit operation counts and assertions for both
maintenance strategies. No corpus files are redistributed with this code.
