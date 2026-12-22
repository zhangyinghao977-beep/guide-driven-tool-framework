# Time and space accounting, including the embedding engine

Follow-up to [matched input and verification](FAIR_RETRIEVAL.md) and the
[54,000-field comparison](VECTOR_COMPARISON.md). Each arm was run in a fresh
Linux process. The actual CPU MiniLM quantized ONNX model was loaded,
all field embeddings computed in batches of 128, and a real FAISS
HNSW index constructed on those vectors. Scope and field source data
are the same benchmark fixtures. No GPU, no generation model or network
serving process is included.

Run script `space_cost.py --scale fair63|schema54000 --arm symbol|bm25|dense`.
For dense, use `--model model --ann` with the pinned model, tokenizer and
dependencies in VECTOR_COMPARISON.md. Configure
`OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4`. The model file hashes were
verified again.

## Time (earlier retrieval measurements; medians)

| Fixture | Symbol index build / lookup | BM25 build / scoped lookup | Dense encoding / scoped lookup | Query encoding |
|---|---:|---:|---:|---:|
| 63 fields | 0.2333 ms / 0.00510 ms | 1.3666 ms / 0.01972 ms | 209.3345 ms / 0.03508 ms | 1.25903 ms |
| 54,000 fields | 0.0548 s / 0.00686 ms | 0.9108 s / 0.08147 ms | 77.3684 s / 0.03598 ms | 2.70369 ms |

The 54,000-field times come from the earlier scope-filtered retrieval
runs, with the symbol/BM25 figures measured on the corresponding same
fixture. HNSW construction took 1.1632 s in that earlier run.
The new memory-instrumented dense arm took 175.10 s wall time including
model loading, encoding, query, HNSW construction and serialization.
This is a separate measurement, not a comparable isolated build duration.
Timing is hardware/workload dependent; no production service latency claim.

## Index structures and process memory

Bytes below are direct measured sizes, using decimal MB when converted.
Python reachable object size deduplicates shared object identities with
sys.getsizeof; it is not disk serialization size or incremental RSS.
Dense matrix payload is ndarray.nbytes. HNSW serialized size includes its
own vector copy and topology. Process live resident memory and high-water
mark come from /proc/self/status before optional introspection/serialization.
The symbolic implementation uses the actual BitmapGraph for fair63; for
schema54000 it uses the actual set-posting index from the prior scale
retrieval benchmark, not an ideal packed symbol or bit-plane encoding.

| Fixture | Arm | Index object/payload bytes | Live process bytes after indexing |
|---|---|---:|---:|
| 63 | Symbol BitmapGraph | 34,518 | 15,904,768 |
| 63 | BM25 postings + scoped weights | 108,281 | 15,958,016 |
| 63 | Dense array | 96,768 | 155,156,480 |
| 63 | HNSW (also retaining dense array) | 106,158 serialized | 170,098,688 |
| 54,000 | Symbol set postings | 16,943,768 | 98,000,896 |
| 54,000 | BM25 postings + scoped weights | 70,939,779 | 266,731,520 |
| 54,000 | Dense array | 82,944,000 | 393,912,320 |
| 54,000 | HNSW (also retaining dense array) | 90,735,546 serialized | 492,662,784 |

For dense, after one query: 155,230,208 bytes (63), 393,986,048 bytes
(54,000). At each shown after-index/after-HNSW checkpoint the observed
VmHWM equaled VmRSS. The later serialization can temporarily raise memory
and is excluded from these checkpoint values.

The 63-field symbolic alias posting **bit payload only** is 86 bytes;
the complete BitmapGraph object also retains IDs, keys, ownership,
other relations and Python-object overhead. It is incorrect to compare
just 86 bytes to the full model process as though they were the same
measurement.

The same scope metadata is shared: reachable Python scope objects 6,956
bytes (63) or 3,720,040 bytes (54,000); same UTF-8 field documents
7,140 or 5,496,000 bytes, respectively. Documents and scope metadata
are excluded from the isolated index figures but present in the process
measurements. Baseline process after preparing the common fixture is
approximately 15.7–15.9 MB (63) or 81.7–81.9 MB (54,000), including
Python, registered fields, documents, and other allocated memory. Process
RSS includes allocator retention/caches and transient build history,
not purely the index's retained logical payload.

## Include the embedding model and runtime

- Quantized model weights: 22,972,370 bytes.
- Tokenizer: 711,661 bytes.
- Total model+tokenizer disk files: 23,684,031 bytes.
- Whole process immediately after loading inference engine/model but before
  corpus encoding: 102,412,288 bytes (63) and 127,815,680 bytes (54,000).
- Whole process after corpus encoding and query: 155.23 MB and 393.99 MB
  respectively. These values already include the model/runtime; do not add its
  disk file size again to the resident-memory figures.
- A persisted dense array plus these model/tokenizer files would have
  106,628,031 bytes of raw payload at 54,000 fields; HNSW plus the same
  files would have 114,419,577 bytes, excluding common source/metadata,
  application/dependency files, and serialization overhead not in those
  payloads. Neither is an observed deployment disk total.
- The HNSW test kept both the exact matrix and the approximate index because
  the diagnostic compares both; a deployment using just HNSW need not
  duplicate the vector array. The measured 492.66 MB process is not a
  minimum deployment memory requirement. Model memory may also be amortized
  if shared across many retrieval tasks.

This experiment finds a clear cost advantage for exact registered symbolic
selection in the known, structured schema fixture. It does not prove a
general speed/space dominance for all implementations, raw natural-language
understanding or unregistered knowledge discovery.
