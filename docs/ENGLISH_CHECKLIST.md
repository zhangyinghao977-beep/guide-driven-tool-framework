# English technical checklist and roadmap

Guide-Driven Tool Framework | 2026-12-22 | Research prototype

## 1. What the framework is

A model-independent tool architecture that keeps business knowledge, workflow
definitions, reasoning, access authorization, execution, and receipt validation
separate. A person or LLM may provide the logic. The tools do not acquire
authority merely because a reasoning actor proposes an operation.

### Architecture checklist

- [x] Explicit knowledge objects: fields, tables, business definitions, field
  usage rules, relationships, and direct references to registered JOIN conditions.
- [x] MainGuide and SubGuide as registered workflow knowledge, with declared
  inputs, outputs, transitions, exception handlers, cleanup and escalation.
- [x] Independent Prepare and Inspect stages reading the same versioned
  knowledge, with an execution-boundary check that the Guide cannot bypass.
- [x] Symbolic reference scopes and bitmap set operations (AND, OR, scoped NOT)
  for **minimum complete candidates**: all and only candidates consistent with
  the known registered conditions. Missing knowledge or ambiguous intent is
  not resolved by arbitrary ranking.
- [x] Reuse of existing knowledge and registered relationships. New scene
  declarations do not grant access or rewrite existing definitions.
- [x] Explicit runtime capability registration, publication validation, and
  independent caller authorization.
- [x] Cross-tool composition by exact scene reference, with distinct child
  question IDs, pinned publication snapshot, and independent grants.
- [x] Audit and receipt separation. Missing receipts do not establish success;
  invalid publication retains the prior working snapshot.
- [ ] Durable Git-style DLC knowledge governance, scoped branch ownership,
  review and conflict-checked merge publication. Design only.

## 2. Reproducible demonstrations and evidence

Run the core Python standard-library regression tests from the repository root:

```bash
cd prototype
python -m unittest discover -s . -p 'test_*.py' -q
```

**Current verified result: 138/138 tests passed.** The neural benchmark has
separate optional dependencies and public model files.

| Demonstration | Evidence and scope |
| --- | --- |
| Data query | Real in-memory SQLite execution, field usage, JOIN/EXISTS rules, independent grants |
| Document category suggestion | Synthetic extracted text, field-aware evidence, ambiguity sent for review |
| Reservation | Registered business flow, timeout/unknown receipt and exception handoff |
| Carton conversion | A separately registered capability, available without changing the generic dispatcher |
| Receiving review | Combines category and conversion tools; verifies quantity; human review, not stock entry |
| GeoQuery public test set | 279 held-out questions, 56 attempted, 55 correct result sets; 223 abstentions; not a leaderboard score |
| Index maintenance | 279/279 complete rankings identical after incremental changes versus full reconstruction |
| Physical schema scale | 9,000 synthetic SQLite tables, 54,000 fields, 1,200 correctly verified SQL queries |
| Heterogeneous schema and relation reuse | Seven distinct synthetic layouts; 190 executed queries/replays match the fixture oracle; conflict rejection preserves old scenes |
| Retrieval comparison | BM25, actual quantized MiniLM/FAISS, and symbolic retrieval, with separately reported global and scoped results |
| Matched-reference comparison | 112 authored questions, same knowledge and scope; registered cases and unknown paraphrases evaluated separately |
| Cost measurement | Model weights/tokenizer, vector payload and measured whole-process memory reported separately; no production latency claim |

Key reports:
- [Semantic table constraints](../benchmarks/reference_frames/TABLE_CONSTRAINTS.md)
- [Heterogeneous schema and BM25 control](../benchmarks/reference_frames/HETEROGENEOUS_REUSE.md)
- [Matched-information retrieval](../benchmarks/reference_frames/FAIR_RETRIEVAL.md)
- [Time and space cost](../benchmarks/reference_frames/SPACE_COST.md)
- [Cross-tool receiving review](RECEIVING_COMPOSITION.md)
- [DLC governance design](DLC_GOVERNANCE.md)

## 3. Recommended next extension: interchangeable logic actors

The most useful next experiment is not another larger homogeneous schema.
It is to expose the same Tool/Guide interface to different reasoning actors
while keeping the authoritative knowledge, verification and permissions fixed.

- [ ] Define a small reasoning-actor contract: original request, scoped
  knowledge references, proposal, requested clarification, and evidence
  identifiers. The actor cannot redefine the tool's output contract.
- [ ] Create one human-authored structured proposal adapter and one
  model-driven adapter. A deterministic scripted adapter may test plumbing,
  but must not be called a real LLM run.
- [ ] Use the same read-only receiving or data-query scenario, same scope,
  same registered rules, same expected result sets and same negative cases.
- [ ] Check whether both actors can produce accepted proposals, whether the
  service rejects unsupported or unauthorized proposals, and whether it
  distinguishes an unknown result from a failed or confirmed operation.
- [ ] Record candidate coverage, ambiguity/abstention, verification outcomes,
  proposal/validation time, model overhead, and any incorrect accepted
  operations. Run the exact same verifier for both actors.
- [ ] Add an independently confirmed new field alias or relationship,
  then replay the old cases against the previous and new release. Do not
  mistake suggestions for learned or verified knowledge.

### Subsequent extensions

- [x] Isolated configurable continuation experiment: different authorized
  individuals share a persistent question checkpoint; unknown receipts do not
  automatically authorize retry. [Six tests](CROSS_INDIVIDUAL_RECOVERY.md).
- [ ] Integrate durable checkpoints into the generic runtime, with real receipt
  authentication, operation-attempt identities and independent grants.
- [ ] More diverse independent templates, missing knowledge and conflicting
  field/metric definitions in the schema and tool layer.
- [ ] Git-style DLC branch/commit/merge lifecycle, scoped approval, whole
  merged-snapshot conflict checks, and release rollback without erasing history.
- [ ] Real-world pilot with authorized de-identified data and measurable
  deployment constraints. Do not publish employer data or private material.

## 4. Public repository readiness

- [x] Provide an English architecture summary and checklist.
- [x] Link executable code, repeatable tests, and limitations in the reports.
- [ ] Provide a short English demo walkthrough and consistent English names for
  the sample requests, without replacing the Chinese documentation.
- [ ] Add a minimal CI workflow for the standard-library test suite.
- [ ] Add an optional pinned benchmark dependency manifest and reproducible
  model download instructions with checksums.
- [ ] Audit all public artifacts for accidentally retained private information
  before external sharing.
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

The key design claim to test next is whether logic can change while the tool
contracts, authoritative knowledge, and safety boundary remain invariant.
