# Registered composition, scoped rules, and independent verification
**2026-12-25 | Independent synthetic experiments / 独立合成实验**

All fixtures are generated locally from fictional schemas and records. No real
customer, employer, service credentials or physical SQLite database files are
included. Each experiment uses its own conditions and denominators; do not sum
them as one benchmark. These tests investigate particular mechanisms, not
production authorization, natural-language understanding, or a complete RAG
comparison. The design baseline is `bab611442bc3893df6cae5e0a0ea93530fc86c93`.

## Evidence at a glance

| Experiment | Independent evidence (original run) | Boundary |
| --- | --- | --- |
| [SQL reuse](sql_reuse/README.md) | 9,000 physical tables; 30,000 hot requests per arm, 25,949 executed and 4,051 stopped, all compared with independent Python expected results. | Correct confirmed input first; four construction strategies, not competing LLMs. Independently cached SQL fragments are a control, not the final field-use tree. |
| [Table/field usage tree](usage_tree/README.md) | 9,000 tables; 33,000 requests per arm per repeat, 21,000 executed correctly, 12,000 stopped for four distinct reasons. | Scoped rules must stay scoped; a field-local filter is not a global WHERE. |
| [Independent verification and fallback](independent_fallback/README.md) | 9,000 tables; 13 independent cohorts of 3,000. Rebuild corrects five cache-fault cohorts; shared translation faults blocked. A self-consistent but semantically wrong authority produces 3,000 wrong results. | Limited SQL grammar, mock authorization; internal consistency cannot by itself establish external business truth. |
| [Common reference frame (earlier control)](reference_composition/README.md) | 9,000 tables; common dimensions and aggregation-grain controls. | **Superseded for execution authority**: a common frame alone does not authorize a combination. |
| [Explicit registration (corrected)](registered_composition/README.md) | 9,000 tables, 9,750 registered relations; six separate 3,000-request cohorts and negative tests. | Only an actively registered composition contract can permit execution; no inferred JOIN authority. |
| [Multi-table composition policy](composition_policy/README.md) | 9,000 tables, 1,821,600 rows; 144,000 candidate chains, 108,420 legal SQL executions matched the oracle; 35,580 stopped. Raw join would alter 105,319 legal-chain results. | Limited two-hop nested EXISTS contract, not arbitrary n-hop JOINs. 93.7% fewer *additional registration entries*, not measured work hours, storage or labor savings. |
| [Three independent direction probes (Shu Ying)](new_directions_bundle/README.md) | Tuple-scoped authorization; 24 policy permutations; two separately seeded 200-trial external-write simulations with different fault populations. | Small isolated fixtures, not scale or head-to-head reliability proof. Native remote idempotency and actual concurrent transactional enforcement are still needed. |

## Replay / 复现

Python 3.10+ and SQLite, standard library. The runner copies scripts and
configuration into a fresh temporary directory, leaving recorded evidence
untouched. Run from the repository root:

```bash
python benchmarks/reference_frames/20261225/run.py client_contract
python benchmarks/reference_frames/20261225/run.py new_directions
python benchmarks/reference_frames/20261225/run.py composition_policy
```

Other choices: `sql_reuse`, `sql_reuse_controls`, `usage_tree`,
`independent_fallback`, `reference_composition`, `registered_composition`.
Full-scale cases may take longer, and timing results vary by machine.
The SQL reuse recorded summary retains invariant fields once and varying numeric
values as medians and ranges; replay regenerates the full observations.
Other small JSON summaries retain their original per-cohort observations.

The small client contract tests use the actual public graph-query service and a
deliberately narrow, fictional two-slot translator. They assert that a changed
slot is preserved across English comma, Chinese comma and enumeration comma,
and independently distinguish a stale work order requiring material repair
from ambiguity requiring user clarification. Both paused paths execute no SQL.
These do not constitute testing of a general language model or an actual
enterprise client's translator. The separate deterministic revoke test forces
revocation between precheck and execute under the local mock lock.

## Interpretation / 边界

- A source is registered authority within the system, not necessarily objective
  business truth. Internal verification detects inconsistent/invalid material;
  silent but internally consistent error needs independent external evidence.
  Explain the actual business definition and reference frame to its authorized
  recipient so that they have a chance to correct it.
- A-B and B-C registrations do not imply that A-B-C is legal. A composition
  contract explicitly governs purpose, binding, grain, cardinality, population,
  and applicability. Similarity, including vector similarity, can locate
  candidates but does not grant execution authority.
- The published two-hop policy is a specific declaration, not a claim that
  the existing OCR validator is now fully configurable. The independently
  governed publication-policy layer remains an extension.
- For uncertain external writes, eventual consistency makes read-back ABSENT
  inconclusive. A retry requires a remote native idempotency key (or an
  authoritative proof of non-dispatch); a locally assigned key alone is not
  enough. Keep UNKNOWN distinct from confirmed failure.

## Historical record / 原始证据

Large recorded outputs remain accessible at the exact pre-refactor revision through the [evidence index](../../EVIDENCE.md). Current replays use the shared `python benchmarks/run.py <experiment>` entry point; the dated runner is a compatibility wrapper. Timing observations are not overwritten.
