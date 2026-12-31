# Guide-Driven Tool Framework

**A deterministic, zero-third-party-dependency execution and verification layer for AI tools.** A model or human drafts a work order; registered knowledge, independent access checks and a fail-closed Guide state machine govern execution and explicit receipts.

**Quick check · Python 3.10+** (no model, network, account or package install):

```bash
python3 -m unittest discover -s prototype -p "test_*.py"
```

**205/205 tests passed** (4.088 s in a local UTF-8 run; timing varies) · **242 relative Markdown links, 0 missing paths** · **Python standard library only** (core; optional benchmarks add dependencies).

[Architecture and request lifecycle](docs/ARCHITECTURE_LAYERS.md) · [Architecture tour / 中文大资料片](docs/ARCHITECTURE_TOUR.zh.md) · [Flagship showcase / 旗舰资料片](docs/FLAGSHIP_SHOWCASE.zh.md) · [Governed knowledge / 第三资料片](docs/EXPANSION_03_GOVERNED_KNOWLEDGE.zh.md) · [Bidirectional reconstruction / 第四资料片](docs/EXPANSION_04_BIDIRECTIONAL_KNOWLEDGE.zh.md) · [Two business expansions / 项目一与项目二](docs/BUSINESS_EXPANSIONS_20261230.md) · [Reproducible evidence](benchmarks/EVIDENCE.md)

![Client/server trust boundary and shared core, pluggable capabilities, business workflows](docs/architecture-overview.svg)

指南驱动工具框架：模型负责理解与拟稿，服务端依据已登记的知识、流程、权限与实际访问范围独立校验，执行并返回明确回执。

This is an **executable research prototype**, not a production MCP server. New business workflows should reuse the same core and registered capabilities without rewriting the dispatcher. The examples and counterexamples are designed to be easy to verify, not to promise universal correctness.

## Flagship showcase / 旗舰资料片

```bash
python3 prototype/expense_recon_example.py
```

One admitted question ID flows through registered company/action scope,
extracted-material checks, scoped terminology, and the actual verified Query
Tool. The [showcase](docs/FLAGSHIP_SHOWCASE.zh.md) links the original
[read-only expansion](docs/EXPENSE_RECON_READONLY.zh.md), optional Wren-backed
execution DLC, independent LangGraph/Wren comparisons, and the separately
reviewed five-act demonstration. The optional Wren adapter independently
checks the transformed artifact before database execution; arbitrary semantic
plan equivalence and the final two write/recovery acts are not claimed.

## Verify a business rule / 开箱即验

```bash
python3 prototype/query_extensions.py
```

**One business question / 一个最小案例：** Count loan records that have a
registered reminder. A loan may have multiple note rows; only the registered
reminder type is eligible. The requested grain is the loan, not the note.

| Controlled change / 对照 | Actual expected observation / 预期观测 |
| --- | --- |
| Ordinary JOIN then count (deliberately incorrect grain) | 5 |
| Registered existence relation (EXISTS) | 3; demo X1 |
| Add another matching child note | Still 3 |
| Remove the registered reminder-use rule in an isolated copy | 4 |
| Deny a required child field or omit its scope | DENIED; no SQL; demo X5 covers missing child scope |

The [11 executable tests](prototype/test_query_extensions.py) check these
results against a real, fictional, in-memory SQLite database. They also test
a tampered plan, a forbidden field and an unsupported one-to-many join.

**Challenge it / 尝试反驳：** run only the knowledge-rule ablation:

```bash
python -m unittest discover -s prototype -p "test_query_extensions.py" -k test_child_status_rule_removal_control -v
```

That test removes just the outgoing `requires_rule` relation of
`join.loan_reminders` from a freshly loaded catalog copy and expects 4 rather
than 3. The original catalog stays unchanged. Try another predicate, child
row, grant or relation and supply an independently calculated expected result.
This is precisely the limitation being studied: structural verification cannot
discover an internally consistent but wrong authoritative business definition
without independent evidence.

## Architecture / 职责分离

| Read these four files / 四个核心入口 | Responsibility |
| --- | --- |
| [query_graph_v3.json](prototype/query_graph_v3.json) | Knowledge objects and explicit relations; additive v3 release over immutable [v2](prototype/query_graph_v2.json) |
| [knowledge_graph.py](prototype/knowledge_graph.py) | Shared index graph, dependency traversal and Guide/Tool contracts; [graph_query.py](prototype/graph_query.py) implements the query example |
| [framework.py](prototype/framework.py) | MainGuide transitions, exceptions, cleanup and terminal receipts |
| [unified_host.py](prototype/unified_host.py) | Register capabilities, publish knowledge/scenes, resolve scope and dispatch |

**Base / DLC / Expansion:** the base provides running mechanisms, not just empty
interfaces; DLC supplies optional reusable capabilities; expansions register
business rules and Guides using that same runtime. See [layer boundaries and
request lifecycle](docs/ARCHITECTURE_LAYERS.md).

索引命中不是执行授权；A-B、B-C 分别成立也不代表 A-B-C 可用。MainGuide
和 SubGuide 负责流程，缺少的 Tool 能力仍需独立开发。Prepare 与 Inspect
读取同一已登记知识，但执行各自的职责；不把拒绝、澄清和未知伪装成空结果。

**Actual access scope / 实际访问范围：** The graph-query path independently
parses the emitted closed SQL grammar, compares relation placement,
projection, row predicates and bound parameters against registered knowledge
and the checked grant, then rechecks the exact frozen artifact at Execute.
The authorization snapshot is taken at the first permission check; a later
revocation affects a new operation, not an already-authorized one. This is an
explicit prototype policy, not a distributed authorization guarantee.
See [scope verification and reproducible controls](docs/SQL_SCOPE_VALIDATION.md).

## Test a second scene / 验证复用

```bash
python prototype/demo_unified.py
```

One Host issues request IDs and handles query, document routing and reservation.
A new invoice expansion reuses the registered query Tool and Guide: valid amount
100, non-refund count 2, refund-audit amount 400, using field/table usage leaves
and explicit reference frames. The JOIN field-use expansion permits y in the combined scope (amount 300) and rejects x before SQL, with a conflict reason. See [relationship field-use composition](docs/ARCHITECTURE_LAYERS.md#relationship-field-use-composition) and [knowledge usage](docs/ARCHITECTURE_LAYERS.md#knowledge-usage-and-fixed-reference-frames). Publishing an unchanged
additive north-return scene makes it available (result 1), while the original
monthly query still returns 3. The carton Tool remains unavailable until its
executable capability is independently registered. See [scene merge and
compatibility validation](docs/SCENE_PUBLICATION_MERGE.md).
The old callable entry is a research compatibility view of the same runtime,
not another maintained dispatcher or a stable production API.

The [connected invoice expansion](docs/EXPENSE_RECON_READONLY.zh.md) runs a registered parent Guide and the same actual Query Tool under one admitted question ID. It distinguishes authorized company/action scope and jargon ambiguity, verifies extracted material, and compares the reported total against a fanout-safe result. It does not perform real OCR or write to external systems.

Other runnable examples:
[document routing](prototype/routing_example.py),
[reservation](prototype/registered_reservation.py),
[carton conversion](prototype/carton_tool.py),
[receiving review](docs/RECEIVING_COMPOSITION.md), and
[OCR/query composition](benchmarks/reference_frames/20261224/ocr_query/README.zh.md).

## Evidence / 独立实验与复现

```bash
python -m unittest discover -s prototype -p "test_*.py" -q
python benchmarks/run.py --help
```

The default standard-library suite has 205 regression tests. Large studies have
separate workloads, denominators and optional dependencies. The benchmark
runner isolates every replay; historical observations stay at pinned commits
in the [evidence index](benchmarks/EVIDENCE.md), not overwritten by new runs.

| Research topic | Evidence / 边界 |
| --- | --- |
| [Public GeoQuery](benchmarks/geoquery/README.md) | Registered templates: 55 exact matches out of 279 total; no success on held-out query groups |
| [Reference frames and relation scale](benchmarks/reference_frames/README.md) | 9,000 physical tables; symbol/vector comparisons, candidate and storage costs |
| [December 24](benchmarks/reference_frames/20261224/README.md) | Local reconstruction, durable and scoped publication, hot access, OCR/query |
| [December 25](benchmarks/reference_frames/20261225/README.md) | Field-use trees, SQL reuse, independently checked composition and recovery |
| [DLC scope governance](docs/DLC_GOVERNANCE.md) | Independent branches, merge validation and authority |
| [Cross-individual recovery](docs/CROSS_INDIVIDUAL_RECOVERY.md) · [item receipts](docs/ITEM_RECEIPT_REUSE.md) | Continuation and dependency-scoped rechecking |

[English technical checklist](docs/ENGLISH_CHECKLIST.md) ·
[Original detailed design narrative](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/README.md)

## Limits and useful contributions / 边界与讨论

Research prototype, not a production MCP service, security certification,
arbitrary-SQL verifier (the implemented verifier is restricted to the registered closed grammar), language-model benchmark or distributed transaction
guarantee. In particular, an unknown external write is not confirmed failure;
eventual-consistency ABSENT requires further evidence or native idempotency.
The 93.7% reduction reported in one limited two-hop experiment is the number
of additional registered paths, not work hours. A successful fixture does
not establish a universal solution.

The most useful contribution is a reproducible counterexample: state the
business question and expected result, provide the smallest authorized
synthetic/public fixture, identify the changed condition, and report actual
output and version. New mechanisms are added to answer a research question,
not to promise deployment, integrations or user support. Employer data and
private implementation are out of scope.

- [Meeting reschedule / 会议改期资料片](benchmarks/meeting_reschedule/README.md): registered Guide, out-of-order notices, and bound resource receipts.
