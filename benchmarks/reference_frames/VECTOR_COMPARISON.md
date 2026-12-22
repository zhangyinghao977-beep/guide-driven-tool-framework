# Neural vector retrieval versus symbolic schema indexing

Companion to the [physical schema benchmark](SCHEMA_SCALE.md), on the same
synthetic multi-domain SQLite schemas with explicitly registered field
semantics. This compares the **retrieval component** of RAG, not generation,
end-to-end natural language understanding, or production throughput.

## Reproducibility

Use Python with numpy 2.5.5, onnxruntime 1.32.0, tokenizers 1.0.0 and optional
faiss-cpu 1.16.1. The quantized ONNX weights and tokenizer are fetched separately,
not redistributed. [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2);
[ONNX conversion at fixed revision](https://huggingface.co/Xenova/all-MiniLM-L6-v2/tree/cb3d680149bf9a3209564e1b27ab3bb355b65707).

- `onnx/model_quantized.onnx` SHA256: `afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1`.
- `tokenizer.json` SHA256: `da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0`.
- Save files as model/model.onnx and model/tokenizer.json.
- `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 python benchmarks/reference_frames/vector_scale.py --model model --domains 10 100 1000 3000 --queries 150`.
- `python benchmarks/reference_frames/address_scale.py` (stdlib only).

Actual transformer inference uses CPU quantized ONNX, attention-mask mean
pooling and normalized 384-dimensional vectors. Each field document contains
the same scope, table role and meaning known to the symbolic index, plus
physical names. Each query is constructed from canonical scope, role and
meaning. No test labels are fed into embedding inference. The exact target is
the unique registered object, and the equal scope/role/meaning is asserted.

Compare global dense cosine (exact search), FAISS HNSW (M=16,
efConstruction=40, efSearch=64), dense retrieval with an exact scope filter,
dense retrieval with scope+role filters, and explicit symbol intersection.
The last two dense methods are hybrid/metadata-filtered RAG retrieval, not
unfiltered vector search. No arbitrary prompt parsing is tested.

## Actual measurements

Top-1 / Top-5 correct field counts out of 150:

| Physical tables | Fields | Global exact cosine | Global HNSW | Scope + dense | Scope + role + dense | Symbol |
|---:|---:|---:|---:|---:|---:|---:|
| 30 | 180 | 31 / 98 | 31 / 98 | 150 / 150 | 150 / 150 | 150 / 150 |
| 300 | 1,800 | 5 / 17 | 5 / 16 | 150 / 150 | 150 / 150 | 150 / 150 |
| 3,000 | 18,000 | 3 / 9 | 3 / 9 | 150 / 150 | 150 / 150 | 150 / 150 |
| 9,000 | 54,000 | 3 / 9 | 2 / 8 | 150 / 150 | 150 / 150 | 150 / 150 |

| Tables | Registered-symbol index build (s) | Dense field encoding (s) | HNSW build (s) | Dense vector payload (bytes) |
|---:|---:|---:|---:|---:|
| 30 | 0.0004 | 0.5224 | 0.0056 | 276,480 |
| 300 | 0.0013 | 2.7952 | 0.0386 | 2,764,800 |
| 3,000 | 0.0175 | 27.2272 | 0.3662 | 27,648,000 |
| 9,000 | 0.0548 | 77.3684 | 1.1632 | 82,944,000 |

Median CPU wall times in milliseconds; embedding time excluded from the
retrieval columns and shown separately:

| Tables | Query embedding | Global exact | HNSW | Scope + dense | Scope + role + dense | Symbol |
|---:|---:|---:|---:|---:|---:|---:|
| 30 | 3.45443 | 0.04389 | 0.05417 | 0.02656 | 0.01458 | 0.00257 |
| 300 | 2.01449 | 0.12798 | 0.06190 | 0.02796 | 0.01433 | 0.00329 |
| 3,000 | 2.67944 | 1.50775 | 0.17503 | 0.04201 | 0.02081 | 0.00546 |
| 9,000 | 2.70369 | 3.31152 | 0.17274 | 0.03598 | 0.01566 | 0.00633 |

Encoding and HNSW build are separate; model load was 0.50 s. Payload size
excludes model weights, ANN graph, metadata and process memory. Result
numbers can vary by ANN construction randomness and timing conditions.
The comparison does not include human registration, SQL generation, LLM
inference, or production network latency.

## Exhaustive binary addressing

54,000 field identities require 16 bits since 2^15 < 54,000 <= 2^16.
Represent each bit as a posting set; take an intersection of each bit set or
its complement inside the active identity universe. This creates 16 bit
planes, 108,000 bytes of dense bit payload, plus a 6,750-byte active mask.
All 65,536 possible binary codes were tested: 54,000 mapped to exactly their
registered identity and 11,536 returned empty. A withdrawn identity becomes
unreachable by modifying the active mask without rewriting the planes.
Construction took approximately 76.3 ms and the exhaustive test 2.03 s.
One address query with an already-known ID had median 0.039 ms in the
54,000-field comparison. This is a representation/identity addressing
test, **not** an alternative to discovering a semantic field from a question.
Sixteen bit planes do not encode business constraints without a mapping.

## Interpretation

Global embeddings cannot reliably differentiate the intentionally similar
identifiers of 3,000 independent domains. HNSW accelerates search but cannot
by itself make the semantic representation exact. Filtering by the registered
reference scope shrinks candidates to 18 field documents, or six with the
role filter; in this fixture that restored all 150 top-1 results. This is
evidence for a useful division of labor between symbolic constraints and
semantic calibration, not a proof that RAG always performs badly.
The model is a small English embedding model and the schema contains repeated
patterns. A stronger model, better text design, lexical exact ID search,
hybrid search, or metadata filters may yield different results. Symbolic
selection receives structured selectors and pre-existing definitions, not
raw unconstrained natural language. Do not generalize the speed ratios to
unknown schemas, different hardware, or end-to-end LLM systems.
