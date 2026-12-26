# Guide-Driven Tool Framework
**指南驱动工具框架 · Research prototype / 架构原型**

A model-independent architecture for business tools: knowledge defines the
registered meaning and constraints, Guides define process, Tools implement
capabilities, and independent checks govern execution. 人或 LLM 可以参与逻辑，
但不能通过提案自行授予权限、重写业务规则或伪造执行结果。

## Quick start / 最短入口

Python 3.10+，仅标准库，从仓库根目录：

```bash
python prototype/demo_unified.py
python -m unittest discover -s prototype -p 'test_*.py' -q
python benchmarks/run.py hot_scope_check
```

**Four core files / 四个核心入口**

| Entry | Responsibility |
| --- | --- |
| [framework.py](prototype/framework.py) | MainGuide dispatcher: transitions, exceptions, finally, termination |
| [unified_host.py](prototype/unified_host.py) | capability registration, publication, scoped dispatch and receipts |
| [graph_query.py](prototype/graph_query.py) | symbol index, field/JOIN dependencies, Prepare/Inspect, permission and SQL execution |
| [query_graph_v3.json](prototype/query_graph_v3.json) | catalog delta: extends [v2](prototype/query_graph_v2.json) by eight objects and thirteen relations; base digest and release are checked by [knowledge_catalog.py](prototype/knowledge_catalog.py) |

[English technical checklist](docs/ENGLISH_CHECKLIST.md) ·
[Evidence and exact original replay](benchmarks/EVIDENCE.md) ·
[Full previous design narrative (pinned)](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/README.md)

## 1. Architecture / 职责分离

```mermaid
flowchart TD
    K[Versioned knowledge / 知识] --> P[Prepare]
    K --> I[Inspect]
    G[MainGuide / SubGuide] --> D[Dispatcher]
    D --> P
    P --> L[Logic: person or model]
    L --> I
    I --> A[Independent access and execution guard]
    A --> T[Registered Tool implementation]
    T --> R[Receipt]
    I -->|Missing or ambiguous| H[Clarification or repair]
    T -->|Unknown or exception| H
```

- **Knowledge:** table, field, field usage, rule, relation, scope and Guide/Tool
  reference. Original definitions are not inferred from similar text. The same
  trusted snapshot supports independently implemented checks; it is not a
  guarantee of external business truth.
- **Guide:** inputs, outputs, next nodes, exceptions, cleanup, escalation.
  Guide registration does not install missing executable capability.
- **Tool:** independently registered implementation, input/output contract,
  actual execution and validation. Runtime and data grants are separate.
- **Index graph:** AND / OR / bounded NOT produce candidates relative to
  registered knowledge. JOIN requires an explicitly registered relation, and
  individually allowed links do not imply an allowed multi-table composition.
- **Receipts:** distinguish repair from clarification, denial from empty
  results, and unknown writes from confirmed failure. Do not cache raw query
  results as audit evidence.

## 2. One knowledge source, one runtime / 复用的粒度

The original v2 graph contains 33 objects and 34 explicit edges. The v3 release
adds eight objects and thirteen edges by reference instead of copying the entire
catalog. The expanded graph is identical to the previous full snapshot
(41 objects, 47 edges). The base bytes and release are pinned; a mismatch,
duplicate edge, or object overwrite rejects publication. This publisher-approved
release delta is **not** a business user's scene patch. Scene registration and
data access retain their existing independent restrictions.

[Scenario publication](prototype/scenario_registry.py) is now a compatibility
interface over Publications and UnifiedHost; the prior independent implementation
is retained in [a1c73b0](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/tree/a1c73b0ec979e1842264cef921ac56c454f0c4e9). [Unified Host](prototype/unified_host.py) now accepts its original
additive scene format directly, alongside full-catalog scene manifests, through
an explicitly configured `AdditiveSource` binding. Both formats and the compatibility API use the same publication, dispatch,
query session adapter, additive knowledge compiler and query scene validator. The generic Host still
validates every resulting scene against the installed capability and current
caller grants. No new executable Tool is installed by a manifest. An
unavailable Tool still needs real implementation.

The demo registers the legacy source `library.query.read` against the trusted
v3 base and existing `library.query` capability. Then it activates an unchanged
north-return manifest in the same Host, while full-catalog and other Tool
scenes remain available. See [merge validation](docs/SCENE_PUBLICATION_MERGE.md).


| Example | Mechanism |
| --- | --- |
| [Library query](prototype/query_extensions.py) | SQLite query, required fields and predicates, registered one-to-many EXISTS; no fanout |
| [Document category](prototype/routing_example.py) | Field-scoped text evidence; conflict or missing evidence stops |
| [Reservation](prototype/registered_reservation.py) | Normal, denied and unknown-write paths |
| [Carton conversion](prototype/carton_tool.py) | Add a new registered capability without replacing the dispatcher |
| [Receiving review](docs/RECEIVING_COMPOSITION.md) | Compose two existing capabilities under a pinned scene; no stock write |
| [OCR/query Guide example](benchmarks/reference_frames/20261224/ocr_query/README.zh.md) | Independently reusable OCR and SQL Tools; synthetic example, not production integration |

## 3. Evidence / 已有实验，不叠加分母

All substantial experiments have separate fixtures, denominators and scope.
Read the detailed summaries or replay from the pinned original commit.

| Topic | Evidence |
| --- | --- |
| [GeoQuery](benchmarks/geoquery/README.md) | public-data diagnostic; registered templates only, 55 exact matches out of 279 total; no success on held-out query groups |
| [Reference-frame and relation scale](benchmarks/reference_frames/README.md) | 9,000 physical tables; candidate set, space/time, actual vector and symbolic comparisons |
| [December 24](benchmarks/reference_frames/20261224/README.md) | immutable source addresses, local reconstruction, durable and scoped DLC publication, hot index, cross-Tool OCR |
| [December 25](benchmarks/reference_frames/20261225/README.md) | scoped field rules, SQL reuse, independent fallback, explicit composition, policy/recovery controls |
| [Governance](docs/DLC_GOVERNANCE.md) | independent branch scopes, merge authority and conflict checking |
| [Cross-individual recovery](docs/CROSS_INDIVIDUAL_RECOVERY.md) · [item receipts](docs/ITEM_RECEIPT_REUSE.md) | continuation and dependency-scoped recheck, not production authentication |

One benchmark runner: `python benchmarks/run.py --help`. The previous dated
runner commands still work. Every replay starts in a new temporary directory.
The shared publication engine, two composition fixtures, and run configuration
do not collapse independent evaluation contracts into one benchmark.
Original large JSON observations are preserved at the exact historical Git
revision, indexed with hashes in [EVIDENCE.md](benchmarks/EVIDENCE.md).

## 4. Honest boundaries / 证据边界

This is a research prototype with synthetic and public-data diagnostics:
no production deployment, security certification, arbitrary SQL AST verifier,
real identity/permission service or distributed transaction guarantee.
Internal validation cannot detect every internally consistent but incorrect
business definition. Explain meanings to authorized external recipients and
preserve a correction path. A remote eventual-consistency ABSENT is not proof
of non-dispatch; native idempotency or stronger evidence is needed for retry.

The independent publication-policy layer remains an extension, not a fully
configurable OCR validation engine. The 93.7% reduction in one limited two-hop
experiment concerns additional registered paths, not work hours. Architectural
generality is a hypothesis to keep testing rather than a production claim.
