# Reference frames, scoped publication, and composable tools
**2026-12-24 | Isolated synthetic experiments / 独立合成实验**

These experiments investigate a practical question: can knowledge representation,
access paths, versioned workflow definitions and execution capabilities be
maintained separately without losing auditability? All source records are
synthetic; no employer materials, actual customer data, or proprietary
implementation are included.

The main tool runtime remains the standard-library prototype. These are
separately runnable experiments, not claims of production integration. The
original measurement base was commit `5293cab880bd66575bea6932e74ffc761cb4422f`.
Each experiment reports its own denominator; do not sum repeated runs, versions
or nested cohorts into a larger dataset.

## Evidence at a glance / 实证索引

| Experiment | Independent evidence | Important limitation |
| --- | --- | --- |
| [Encoding collisions](collision/README.zh.md) | 54,000 source records, 27,000 pairs. Complete sparse-vector and symbolic posting lists retain every address; within scoped revisions all 54,000 are recovered. | Exact sparse hash features, not learned semantic embeddings or RAG. |
| [Impact scope](impact/README.zh.md) | 54,000 receipts and 300 aggregates per case; seven rule-change cases and eight scope gradients agree with independent recomputation. New rules require new-scope discovery. | Registered predicates and priority; not automatic semantic learning. |
| [Continuous publication](continuous/README.zh.md) | 50 release changes, 51 immutable in-memory snapshots. Each release matches full recomputation on all 54,000 records. Old reverse indexes miss affected records in 31 transitions. | Simulated publication guard, fixed source coordinate; not persistent multi-writer execution. |
| [Durable publication](publication/REVIEW.zh.md) | SQLite WAL: three pre-commit process exits roll back, lost post-commit acknowledgement is idempotent, five two-process races reject stale writer; 10 persisted versions revalidated. | Single SQLite node; actual authentication, distributed consensus and power-loss testing are outside scope. |
| [Scoped DLC branches](branches/README.zh.md) | 300 separately projected branch files, 180 records and 3 rules each; 300 editor processes, 10 merge batches, 54,000 local receipts agree with the merged main version. Seven conflict/authority probes reject. | Test identity binding and separate files, not an OS security sandbox. Global constraints must be registered by an authorized maintainer. |
| [OCR / query composition](ocr_query/README.zh.md) | Two Guide configurations reuse the same three adapters; Tesseract and read-only SQLite, 200 synthetic invoices per Guide, 200/200 expected dispositions each. Seven invalid workflow definitions rejected. | Clean synthetic images, no production MCP network, real identity or arbitrary workflow safety claim. |
| [Hot access and compact codes](hot_access/README.zh.md) | Same 54,000 source records; 32 queries per access path, complete 9-column outputs and SHA-256 agree. Four paths and two compact-code controls; separate serial control. | Timing varies with scope, Python/SQLite threading, caching and hardware; repeated full load is a deliberately expensive baseline. |

## Design claims we can defend

- A shared index can map identical encodings to several immutable source
  addresses; it need not merge their meanings.
- A changed reference scope can be evaluated against both its previous reverse
  relations and its newly applicable registered scope.
- Local reconstruction is advantageous only relative to affected scope and
  costs. When scope is broad, a full derived rebuild can be preferable.
- A branch can edit a local projection; independent validity does not imply
  validity after merge. Publish against the merged candidate and current
  authority, not merely a successful branch test.
- An existing capability can be reused by a new Guide; safety-relevant tool
  contracts and publication validation are not ordinary branch-editable
  workflow preferences.
- Unknown or malformed scope is not the same as a registered empty selection.

## Replay / 复现

Run from the repository root. The replay helper copies scripts and required
prototype sources to a new temporary directory, preserving the recorded JSON
results in the repository.

```bash
python benchmarks/reference_frames/20261224/run.py hot_scope_check
python benchmarks/reference_frames/20261224/run.py impact
python benchmarks/reference_frames/20261224/run.py publication
python benchmarks/reference_frames/20261224/run.py branches
```

Direct root-level compatibility: `python -m unittest discover -s benchmarks/reference_frames/20261224/hot_access -p test_scope_contract.py`. The public runner remains the CI entry point; both use an isolated temporary database.

Other choices: `collision`, `continuous`, `ocr_query`, and `hot_access`.
Most experiments require only Python 3.10+ and SQLite. The collision experiment
uses scikit-learn 1.8.0, numpy 2.3.5 and scipy 1.17.0; OCR requires Pillow,
Tesseract 5.5.0 with English language data and DejaVu Sans Mono. These are optional
experiment dependencies, not core requirements. The deliberately inefficient
32-request repeated-load benchmark in `hot_access` can take several minutes.

The original hot-access measurements used a mutable integer posting dictionary.
The published implementation adds common scope validation across SQL and
symbolic paths and a read-only mapping for coded postings. The new
`hot_scope_check` replays all 32 valid requests and tests 10,000 unknown keys
without mutating the index; no timing results are substituted for the original
recorded measurements. Unknown input is a typed error, not an empty result;
an explicit empty set remains empty.

## Open engineering questions

New raw source registration and coordinate migration; active hot snapshot
publication and invalidation across processes; authoritative current identity
and reference versions; rule acquisition and semantic conflicts beyond the
registered checks; multi-node storage and real business integration. This
suite establishes only the stated mechanisms under controlled conditions.

### Integration replay check

After organizing this directory, the collision, impact, continuous, durable,
branch and OCR replays were rerun successfully in fresh directories. The
core suite passed 148 tests separately. The hot-scope regression passed four
tests, including all 32 valid query outputs and the 10,000-key unknown flood;
the expensive repeated-load timing batch was not rerun during integration.
The historical raw measurement files are unchanged.

## Historical record / 原始证据

Large recorded outputs remain accessible at the exact pre-refactor revision through the [evidence index](../../EVIDENCE.md). Current replays use the shared `python benchmarks/run.py <experiment>` entry point; the dated runner is a compatibility wrapper. Timing observations are not overwritten.
