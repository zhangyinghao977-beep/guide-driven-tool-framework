# GeoQuery index diagnostic: exact matching vs lexical vector vs symbolic index

This is a second, candidate-only diagnostic after the initial GeoQuery evaluation.
It reuses the same fixed public files and the same strict training catalog
described in [README.md](README.md). It is not a new blind split, a full
text-to-SQL score, or a neural RAG comparison. The new retrieval paths never
execute predicted SQL.

## Preprocessing

- The existing training intersection yielded 113 registered template objects and
  248 distinct template/alias rows.
- Each alias retains its own typed slots; we do not combine features from unrelated
  aliases into a single synthetic sentence.
- Build a common concrete-entity dictionary from the public database and known
  training values. Named mentions can have multiple types.
- Build a 150-key inverted index of explicit language/operation/relationship
  tags, lexical terms and actual registered-schema field tags. The symbolic arm
  uses manually registered tag mappings, operator/relationship/negation
  constraints, compatible slot roles and a weighted ranking. These mappings are
  not automatically learned; the lexical arm does not receive the extra
  semantic mappings.
- The lexical vector comparison is sparse TF-IDF-style cosine ranking over the
  same normalized training aliases, not BGE or another embedding model.
- Candidate lists are deduplicated by registered template ID. Report inclusive
  score ties at each cutoff; a top-three list may therefore have more than three
  candidates. Template identity is the reference index target, not proof of
  semantic equivalence or SQL result correctness.

## Result on the same 279 public test questions

127 questions have the reference query template ID in the frozen registry; 152
do not. The following measures count target identity in candidate lists, not
confirmed execution success.

| Retrieval | With a candidate (all 279) | Total candidates before truncation | Known target anywhere /127 | Known top 1 incl. ties /127 | Known top 3 incl. ties /127 | Known top 5 incl. ties /127 | Unregistered targets with candidate /152 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact template | 56 | 56 | 55 | 55 | 55 | 55 | 1 |
| Lexical vector | 278 | 18,117 | 125 | 92 | 101 | 109 | 152 |
| Symbolic index | 269 | 3,610 | 123 | 112 | 119 | 122 | 144 |

For known targets, symbolic top-three inclusion is 119/127 (93.7%) compared with
101/127 (79.5%) for the lexical vector arm. Before truncation, the symbolic
candidate count is 80.1% smaller than the lexical count; its complete candidate
recall is slightly lower (123 vs. 125). With inclusive ties, the top-three lists
contain 806 candidates in the symbolic arm and 886 in the lexical arm across all
279 questions. This matters: the pre-truncation reduction is not an equivalent
measured reduction in final validation time.

The symbolic index has 25 one-candidate questions; 14 contain the reference ID
and 11 do not. The lexical vector arm has 3 one-candidate questions, 2 containing
the target and 1 not containing it. No unique-candidate result from either new
arm is accepted as a confirmed answer. The original exact evaluation is unchanged.

## Diagnostic cases

The stricter symbolic arm excludes four targets which are registered. Inspection
after scoring reveals several distinct mechanisms:

- Relationship labels can be context-dependent: an utterance describing states
  adjoining a named river uses a word associated with a state-to-state border,
  but the referenced relation is a river's route through states.
- Entity recognition can misclassify ordinary descriptive phrases as proper
  names because the same spelling also occurs as a database entry.
- A quantity question about inhabitants is not necessarily a count of rows;
  the answer may be a population-valued field under a superlative constraint.
- A unique remaining candidate is not evidence that every query condition was
  preserved, nor that the correct template was registered.

One concrete improvement: a query asking for a count of rivers in a particular
state reached its registered target in the symbolic arm's leading candidates
when the lexical vector arm's leading three did not include it.

The results motivate relation- and context-aware indexing, not a claim that
the manually defined tags are complete or that all vector approaches behave this
way. The manually encoded tags provide additional information; an appropriate
neural or trained comparator should receive equivalent information in future
tests. Do not retune against these inspected test cases and report the rerun
as unseen evaluation.

## Reproduce

Use the exact source revision and file hashes in [README.md](README.md).

```bash
python3 benchmarks/geoquery/geoquery_index.py --questions /path/to/geography.json --db /path/to/geography-db.added-in-2020.sqlite
```

No public dataset files are copied into this repository. See the previous report
for corpus and paper attribution.
