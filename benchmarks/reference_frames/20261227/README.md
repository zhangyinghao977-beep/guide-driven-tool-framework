# Registered JOIN field-use comparison and exact encoding (December 27)

Recorded comparison: experimental JOIN field-use version built on 0d8eb7b4. The scripts now use the same registrations in the integrated expansion; repeat results are independent, and timings may differ. Use the exact same 8 policy cards per domain, 13 explicit
business scenes, and physical data generator. 3,000 domains, 9,000 SQLite tables,
36,000 rows; independently select one scene per domain (13 scenes rotated,
not 3,000 per scene in this comparison). 24,000 relation cards, 5,538 relation
lookup queries for 3,000 business requests. This is after structured intent
selection, not an NL-to-SQL or full end-to-end RAG agent comparison.

MiniLM source: https://huggingface.co/Xenova/all-MiniLM-L6-v2 (tokenizer.json,
onnx/model_quantized.onnx, downloaded for the test; not to be committed).
ONNXRuntime 1.32.0, tokenizers 1.0.1, NumPy 2.3.5, exact flat cosine, four CPU
threads. Model/query encoding and search times are batched throughput, not
interactive single-request latency.

Result, independent denominator of 3,000 requests:
- exact domain AND relation bitmap: all expected rule identities retrieved;
  actual QueryService with field-use constraints: 3,000 decisions agree with
  the independent predefined oracle.
- pairwise exact-one cardinality control using old QueryService without the
  field-use policy: all 3,000 pass observed cardinality; 1,385 correct allows
  and 1,615 unsafe allows. Prior exact-one implementation is one-join only;
  this adapts its idea pairwise to the two-join fixture. No claim against its
  separate record-level purpose.
- global dense cosine, complete required card identities in top 1/top 5:
  124 / 362. Scoped to known domain: 2,478 / 3,000.
- hypothetical unbound top-1 proposal (applying the same rule semantics to
  retrieved rule contents without exact identity binding): global 31 false
  allows / 130 false refuses; domain-scoped 49 / 122. Other domains happen to
  repeat policy content, so a poor identity hit rate does not mechanically
  imply an equally poor semantic decision rate. No SQL executed on those
  unverified vector proposals.
- strict top-5 identity gate: global 362 can be resolved, 2,638 unresolved;
  domain-scoped all 3,000 can be resolved. This is measured coverage paired
  with verified exact rules, not a full vector-agent execution run.

Storage (incremental to the authoritative shared corpus): bitmap mask/dict
containers approx 5,052,824 bytes; float32 embeddings 36,864,000 bytes and
model/tokenizer artifacts 23,684,031 bytes, total 60,548,031 bytes. Not full
runtime RSS; combined process peak is not used as per-arm memory. No HNSW index.

Build: bitmap 0.0348s, neural embedding 143.011s (load model 0.515s).
5,538 exact lookups 0.004695s, batched vector query encoding 10.6169s,
global cosine 3.4761s, scoped cosine 0.04552s (domain lookup assumed given).
Physical query control accumulated 7.153s field use vs 10.456s pairwise
cardinality+old query; strategies do different jobs, not equivalent outputs.

Separate exact representation logic control: 44 field-use atoms in a single
domain, eight rule contracts, 13 scenes each independently checked 3,000 times
with exact integer bitmap and exact dense Boolean vectors. Both zero
deviations; equivalent logical payload 1,056 bits packed vs 1,056 bytes
NumPy bool. Timing collected concurrently with model preparation; don't use
it to claim isolated speed superiority. No learned semantic embedding here.

## Integrated repro and boundaries

The current shared runtime uses the generic `MaskConstraints` in
`prototype/bitmap_graph.py`. Query-specific usage atoms come from
`Graph.requirements`, and the business rules are registered in the additive
[JOIN field knowledge catalog](../../../prototype/join_field_knowledge.json).
The [published example](../../../prototype/unified_scenes/06_join_field.json)
reuses the existing query capability, Guide and Host.

From repository root:
```bash
JOIN_FIELD_DOMAINS=3000 JOIN_FIELD_ORACLE_CASES=4096 python3 -m unittest discover -s prototype -p test_join_field_sets.py -v
python3 benchmarks/reference_frames/20261227/compare_join_exact_encodings.py
# Optional neural diagnostic; supply public quantized MiniLM model.onnx and tokenizer.json:
python3 benchmarks/reference_frames/20261227/compare_join_retrieval.py --domains 3000 --model /path/to/model
```
The optional neural script needs NumPy, ONNXRuntime and tokenizers
(the recorded version uses the compiled tokenizer API). Do not install these
for the stdlib core. No model weights, generated SQLite files, or external
company data are in this repository.

The earlier exact-one row/cardinality experiment was a different diagnostic:
missing plus duplicate rows can leave overall count and sum unchanged, and
a swapped pairing can even satisfy exact-one. It remains separate from the
integrated field-use check. The pairwise cardinality control above measures
that distinction on the same field-rule fixture; no automatic cardinality
check or arbitrary multi-table composition guarantee is promoted here.

Integrated run: [independent result recording](integrated_scope_recorded.json), 9,000 physical tables, 36,000 rows, fifteen 3,000-case cohorts, 18,000 actual query SELECTs; separate 4,096 balanced logic cases agree with the Boolean oracle in both registration orders. Full default suite: 196 tests.
