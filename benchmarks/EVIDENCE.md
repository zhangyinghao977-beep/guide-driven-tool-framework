# Historical evidence / 历史实验证据

The complete original evidence, sources and reports remain immutable at [be9620c](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/tree/be9620c3ec872bcd375478e8010019084d3a141b). No Git history is rewritten. The main branch keeps callable scripts, input configuration, human-readable summaries and small result files. Bulky recorded JSON is referenced by commit, not copied into every evolving checkout. This is a reduction of the active working tree, not a claim about cumulative Git history storage.

To reproduce the *original* run, clone the repository and check out the pinned SHA in a separate directory (not a dirty working tree):

```bash
git clone https://github.com/zhangyinghao977-beep/guide-driven-tool-framework.git guide-evidence
git -C guide-evidence checkout --detach be9620c3ec872bcd375478e8010019084d3a141b
cd guide-evidence
python benchmarks/reference_frames/20261224/run.py continuous
python benchmarks/reference_frames/20261225/run.py registered_composition
```

To reproduce against the current branch use `python benchmarks/run.py --help`. New output is independent and written to a temporary directory, never substituted for these recordings. See the [December 24](reference_frames/20261224/README.md) and [December 25](reference_frames/20261225/README.md) summaries.

## Evidence ➜ runtime map (current)

Historical diagnostics are not additional installable engines. When a
mechanism is promoted, test the registered runtime independently and preserve
the original diagnostic as an oracle or comparison; do not merge every script
or add historical denominators.

| Family | Destination / state |
| --- | --- |
| GeoQuery registered template, path and candidate intent | Public-data expansion / comparison; exact source and limits in [GeoQuery](geoquery/README.md). |
| Symbolic index, collision, hot access, vector and address comparisons | Base `BitmapGraph` and sealed `Graph` provide exact scope; optimized alternative paths remain optional diagnostics. |
| Impact, continuous, durable publication, branches | Base catalog and atomic candidate activation exist; incremental/durable/branch governance remains independent evidence. |
| Usage tree | Field/table usage leaves and scoped traversal now run inside the real query Tool; mixed-measure and arbitrary composition remain independent evidence. |
| Registered composition, composition policy | Pair registrations and scoped field-use composition are integrated; an arbitrary n-way permission/cardinality contract is not yet integrated. Common frame-only is a superseded authority control. |
| [JOIN field-use sets and neural retrieval](reference_frames/20261227/README.md) | Base mask conjunction + registered query expansion; independent retrieval and exact row-cardinality comparison remain diagnostics. |
| SQL reuse and independent fallback | Actual independent bounded SQL-scope validation exists; cache strategies and fresh reconstruction are experimental alternatives. |
| Client contract, item receipt, new directions A/B/C | Server-generated ID, lifecycle, explicit registered readback exist; clarification revisions, per-item delivery axes, tuple authorization and remote native idempotency remain independently tested. |
| [Flagship execution and comparison](../docs/FLAGSHIP_SHOWCASE.zh.md) | [Recorded Wren backend switching](flagship/wren_switch_recorded.json) within the actual read-only workflow; independent output proof; LangGraph and Wren native semantic comparisons and v2 controls retained as non-runtime evidence. |
| OCR/query workflow | Earlier real-OCR experiment remains separate; the [connected invoice expansion](../docs/EXPENSE_RECON_READONLY.zh.md) uses a synthetic extracted-material fixture, actual registered child Query Tool and parent Host. The full real-OCR and external-write pipeline is not integrated. |

See [base/DLC/expansion boundaries](../docs/ARCHITECTURE_LAYERS.md) for the
current runtime contract. Earlier recorded results retain their own scope.

## Archived result files

| Original file (pinned commit) | Bytes | SHA-256 |
| --- | ---: | --- |
| [reference_frames/20261224/continuous/continuous_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/continuous/continuous_results.json) | 31236 | `a119a56795c0728fd611c7408e51d8b623957b43e5038c80957a74a6066d62e1` |
| [reference_frames/20261224/hot_access/optimized_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/optimized_results.json) | 18412 | `7fb0bb848e353646b47018febdede0c82ffc8fac690160b56e4942778b04281c` |
| [reference_frames/20261224/hot_access/serial_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/serial_results.json) | 40907 | `9cdc5ba2512e233898c5a707396e002546237785291a009b0428457fc88ece8f` |
| [reference_frames/20261224/hot_access/warm_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/warm_results.json) | 33283 | `aabad138b65f1ff678f7a48e2d8e04726076267feb2b064b5000941e27a239ad` |
| [reference_frames/20261224/impact/impact_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/impact/impact_results.json) | 27641 | `251bb3f052af2dfebc761c1aa510e8754b92fe01ebd63c8eed35d57751a6779c` |
| [reference_frames/20261224/ocr_query/workflow_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/ocr_query/workflow_results.json) | 259458 | `fc0f4b92a2b9a3b8518b830f44bd9b1a28ae41a92f1a0173d5ae72cd5faded71` |
| [reference_frames/20261224/publication/durable_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/publication/durable_results.json) | 7400 | `33502b6b02f91b8e4385f5c136e044d548ea69f4e82b480a41fbc2fd869020f9` |
| [reference_frames/20261225/independent_fallback/results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261225/independent_fallback/results.json) | 10900 | `052b9aad0577ab4460050baff6fd923a4003898c1d3c3b257dadfcc242d4d75c` |
| [reference_frames/20261225/reference_composition/results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261225/reference_composition/results.json) | 19492 | `019d46771e51a6fa537b2f26da971812e43c74c565cb2015db5ad36e3590edf7` |
| [reference_frames/20261225/registered_composition/results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261225/registered_composition/results.json) | 21625 | `03441265d83688a72e5f404f521df104c1479c5c0ff63219f383d1d33ad90e9a` |
| [reference_frames/20261225/sql_reuse/recorded_summary.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261225/sql_reuse/recorded_summary.json) | 54346 | `f22cf139466ad2084759742267c7ea3f2d260e2ba6560fe49af3181b6bdade12` |
| [reference_frames/20261225/usage_tree/results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261225/usage_tree/results.json) | 18918 | `b84eb8acb36e17a3a7b003a0f78b7806417450e0ad2327527f0090de212289bd` |

## Meeting reschedule evidence / 会议改期

[Meeting scenario](meeting_reschedule/README.md): registered MainGuide/SubGuide and the optional pinned external resource-pool capability. Independent synthetic evidence, not another base runtime.

## December 30 business expansions / 两个独立业务资料片

[Project 1: query reference frames](query_reference_frame/README.md) and [Project 2: document governance](ocr_document_governance/README.md) are independently reproducible synthetic scenario experiments, with separate denominators and evidence gates. [Shared design and boundary map](../docs/BUSINESS_EXPANSIONS_20261230.md) links governed knowledge evolution and bidirectional reconstruction. The optional neural comparisons do not add dependencies to the core; large generated outputs and model weights are not tracked. No corporate reports or production logs are distributed.
