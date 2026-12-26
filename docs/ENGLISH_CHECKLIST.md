# English research checklist and open questions

Guide-Driven Tool Framework | 2026-12-26 | Research prototype

## 1. What the framework is

A model-independent tool architecture that keeps business knowledge, workflow
definitions, reasoning, access authorization, execution, and receipt validation
separate. A person or LLM may provide the logic. The tools do not acquire
authority merely because a reasoning actor proposes an operation. This is a
reference implementation and evidence set, not a release roadmap for a
production product. Unchecked items are research questions or scope boundaries,
not required product features.

### Architecture checklist

- [x] Explicit knowledge objects: fields, tables, business definitions, field
  usage rules, relationships, and direct references to registered JOIN conditions.
- [x] MainGuide and SubGuide as registered workflow knowledge, with declared
  inputs, outputs, transitions, exception handlers, cleanup and escalation.
- [x] Independent Prepare and Inspect stages reading the same versioned
  knowledge, with an execution-boundary check that the Guide cannot bypass.
  [Closed-grammar SQL scope and bound-parameter verification](SQL_SCOPE_VALIDATION.md)
  checks the actual artifact independently of the compiler.
- [x] Symbolic reference scopes and bitmap set operations (AND, OR, scoped NOT)
  for **minimum complete candidates**: all and only candidates consistent with
  the known registered conditions. Missing knowledge or ambiguous intent is
  not resolved by arbitrary ranking.
- [x] Reuse of existing knowledge and registered relationships. New scene
  declarations do not grant access or rewrite existing definitions.
- [x] Explicit runtime capability registration, publication validation, and
  independent caller authorization. [Full and additive scene publication share
  the generic Host](SCENE_PUBLICATION_MERGE.md).
- [x] Cross-tool composition by exact scene reference, with distinct child
  question IDs, pinned publication snapshot, and independent grants.
- [x] Audit and receipt separation. Missing receipts do not establish success;
  invalid publication retains the prior working snapshot.
- [x] Isolated durable publication and scoped DLC branch merge experiments with
  conflict checks and historical replay.
- [ ] Investigate lifecycle and authorization boundaries under new research
  conditions; production integration is not required for this reference prototype.

## 2. Reproducible demonstrations and evidence

Run the core Python standard-library regression tests from the repository root:

```bash
cd prototype
python -m unittest discover -s . -p 'test_*.py' -q
```

**Current core regression suite: 172 tests.** The neural benchmark has
separate optional dependencies and public model files.

| Demonstration | Evidence and scope |
| --- | --- |
| Data query | Real in-memory SQLite execution, field usage, JOIN/EXISTS rules, independent grants |
| Document category suggestion | Synthetic extracted text, field-aware evidence, ambiguity sent for review |
| Reservation | Registered business flow, timeout/unknown receipt and exception handoff |
| Carton conversion | A separately registered capability, available without changing the generic dispatcher |
| [Item receipt reuse](ITEM_RECEIPT_REUSE.md) | Ten fictional checks across two actors; eight reused, two continued, local recheck on changed dependencies |
| Receiving review | Combines category and conversion tools; verifies quantity; human review, not stock entry |
| [GeoQuery public test set](../benchmarks/geoquery/README.md#first-pass-result) | 279 test questions: 56 confirmed, 55 result matches, 223 abstentions. All 55 matches were on query patterns represented in training; zero matches on held-out query patterns (0/109). Not a leaderboard score. |
| [Layer fault isolation](../benchmarks/geoquery/LAYER_FACTORIAL.md) | Original 279 questions replayed under eight controlled conditions; separate 153-case state-table cohort; identical final outcomes can hide different faults |
| [Registered path recovery](../benchmarks/geoquery/PATH_RECOVERY.md) | 153 derived requests per arm; correct recovery only when an authorized compatible alternate exists; shared-source failure and silent wrong values evaluated separately |
| [Dependency-cover diagnostic](../benchmarks/geoquery/DEPENDENCY_COVER.md) | Exact small-topology cover, 5,967 repeated read-only requests, independent 4,096-path synthetic candidate filtering; no general large-scale optimality claim |
| [Candidate intent](../benchmarks/geoquery/CANDIDATE_INTENT.md) | 183 distinct scoped inputs with two task contracts; actual MiniLM and symbolic retrieval, exact candidate identity and clarification checked separately |
| [Exact relation matrix scale](../benchmarks/reference_frames/RELATION_MATRIX_SCALE.md) | 9,000 physical tables, 54,000 fields; five lossless representations compared at independent relation densities, count and ID delivery separately |
| [December 24 reference-frame experiments](../benchmarks/reference_frames/20261224/README.md) | 54,000-record synthetic fixtures, encodings, durable publication, scoped branches, OCR/SQL composition, hot access; distinct denominators and explicit limitations |
| [December 25 reference-frame experiments](../benchmarks/reference_frames/20261225/README.md) | Separately registered relationship composition, scoped usage, SQL reuse, independent verification, and three isolated controls; no production or RAG performance claim |
| Index maintenance | 279/279 complete rankings identical after incremental changes versus full reconstruction |
| Physical schema scale | 9,000 synthetic SQLite tables, 54,000 fields, 1,200 correctly verified SQL queries |
| Heterogeneous schema and relation reuse | Seven distinct synthetic layouts; 190 executed queries/replays match the fixture oracle; conflict rejection preserves old scenes |
| Retrieval comparison | BM25, actual quantized MiniLM/FAISS, and symbolic retrieval, with separately reported global and scoped results |
| Matched-reference comparison | 112 authored questions, same knowledge and scope; registered cases and unknown paraphrases evaluated separately |
| Cost measurement | Model weights/tokenizer, vector payload and measured whole-process memory reported separately; no production latency claim |

Original detailed observations: [pinned evidence index](../benchmarks/EVIDENCE.md).

Key reports:
- [Semantic table constraints](../benchmarks/reference_frames/TABLE_CONSTRAINTS.md)
- [Heterogeneous schema and BM25 control](../benchmarks/reference_frames/HETEROGENEOUS_REUSE.md)
- [Matched-information retrieval](../benchmarks/reference_frames/FAIR_RETRIEVAL.md)
- [Time and space cost](../benchmarks/reference_frames/SPACE_COST.md)
- [Cross-tool receiving review](RECEIVING_COMPOSITION.md)
- [DLC governance design](DLC_GOVERNANCE.md)
- [Item receipt reuse and dependency-scoped rechecking](ITEM_RECEIPT_REUSE.md)

## 3. Open research questions: configurable cross-individual continuation

Different logic actors (people or models) can use the same Tool/Guide contract.
This is a property of the interface, not a separate architectural performance
claim. Comparing how actors notice missing information or ask for clarification
is a useful optional test of reasoning quality, not evidence that the tool
architecture itself supports interchangeable callers.

One remaining research direction is recoverable collaboration across individuals:
preserve an operation's verified state so an authorized successor can continue
without copying the previous individual's private reasoning or starting over.
Recovery choices are registered in knowledge rather than hard-coded as a
universal behavior.

- [x] Isolated configurable continuation experiment: different authorized
  individuals share a persistent question checkpoint; unknown receipts do not
  automatically authorize retry. [Six tests](CROSS_INDIVIDUAL_RECOVERY.md).
- [x] Isolated item-level receipt reuse: preserve independently verified items,
  recheck only changed dependencies, keep authorization separate.
  [Ten tests](ITEM_RECEIPT_REUSE.md).
- [ ] Keep historical completion evidence and permission to continue separate.
  Explore configurable handling for a late original receipt after manual
  escalation, while retaining the unresolved review state when appropriate.
- [ ] Integrate durable checkpoints into the generic runtime, with real receipt
  authentication, operation/node/attempt identities and independent grants.
- [ ] Test interruption at individual workflow boundaries, including normal
  handoff, separately authorized exceptional takeover, conflicting reference
  releases and uncertain external effects. No blind universal retry.

### Subsequent extensions

- [ ] Optional comparable logic-actor experiment: use the same registered
  knowledge, contracts and independent verifier to compare clarification and
  proposal quality. Clearly distinguish scripted plumbing from real actor runs.
- [ ] More diverse independent templates, missing knowledge and conflicting
  field/metric definitions in the schema and tool layer.
- [x] Isolated branch/commit/merge, scoped approval checks, combined-snapshot
  conflict checks, and versioned rollback. [Dec 24 experiments](../benchmarks/reference_frames/20261224/README.md).
- [ ] Independent evidence for actual authentication, durable runtime checkpoints,
  new source coordinate migration and cross-process hot snapshot publication;
  not a promise to build a production service.
- [ ] Real-world pilot with authorized de-identified data and measurable
  deployment constraints. Do not publish employer data or private material.

## 4. Public research reproducibility

- [x] Provide an English architecture summary and checklist.
- [x] Link executable code, repeatable tests, and limitations in the reports.
- [x] Provide a standard-library minimal example, explicit expected results
  and a falsifiable rule-ablation test in the main README.
- [x] Define [CI for the standard-library suite and hot-scope check](../.github/workflows/ci.yml), using the same public run.py entry point.
- [ ] Add an optional pinned benchmark dependency manifest and reproducible
  model download instructions with checksums.
- [x] Review the Dec 24 public experiment artifacts for private data; keep future
  publication reviews in scope. No employer data in these synthetic examples.
- [ ] Decide and explicitly approve repository licensing; no license is
  assigned by this checklist.

## 5. Evidence boundaries

This is a synthetic and public-data research prototype, not a production
MCP service, a deployed enterprise security system, or a proof that symbolic
reasoning always outperforms neural approaches. Existing tests use registered
business definitions, structured requests or authored phrases. They do not
establish unrestricted natural language understanding or automatic extraction
of new business truths. In the matched 112-question fixture, MiniLM retrieved
27/28 withheld paraphrase targets within top five; after explicit registration
all three retrieval representations recovered 28/28. The same verification
gate prevented unsupported approval. This supports a division of labor,
not a universal ranking of methods.

The next unresolved design question is how a registered workflow can safely
continue across individual handoff and interrupted execution, while allowing
recovery choices to vary by the released policy and verified evidence.
