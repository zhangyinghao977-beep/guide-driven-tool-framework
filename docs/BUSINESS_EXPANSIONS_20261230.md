# Two business expansions: evidence-scoped decisions
## 两个业务资料片：以证据约束决策 · 2026-12-30

This collection is an executable research portfolio, not a production service. It separates two independently evaluated business scenarios while sharing the same Guide-Driven Tool Framework core. Models may draft or explore candidates; exact, registered rules control authorization, applicability and execution. No real company material, production logs, customer identifiers, model weights, or generated databases are distributed.

| Expansion | What it demonstrates | Start here |
|---|---|---|
| **Project 1 — authorized data query and reference frames** | Physical SQL schema scale, registered JOIN semantics, fixed-index stability, typed relation dimensions, reference-frame intersections, independent raw-request checks and measured conditional encoding | [Query expansion and reproduction](../benchmarks/query_reference_frame/README.md) |
| **Project 2 — document extraction, routing and business acceptance** | Synthetic document routing with scoped semantic candidates; four separate evidence gates for source extraction, mapping, calculation/receipt, and historical evaluation; no scoring-to-booking backflow | [Document expansion and reproduction](../benchmarks/ocr_document_governance/README.md) |

**2026-12-31 Project 1 follow-up:** [Execution and historical SQL reuse](../benchmarks/query_reference_frame/execution_followup/README.md) explores nested quantifiers, delivery boundaries, configurable cache coverage and fresh reads. It reuses the same core and leaves Project 2 unchanged.

## Shared design, not another runtime

- [Expansion 03: governed knowledge evolution](EXPANSION_03_GOVERNED_KNOWLEDGE.zh.md): scoped rules, independent role boundaries, candidate release/activation, impact-indexed recomputation. The read-only fictional invoice experiment is a supporting governance scenario, not a second implementation of OCR.
- [Expansion 04: bidirectional reconstruction](EXPANSION_04_BIDIRECTIONAL_KNOWLEDGE.zh.md): stable identities, tree layout vs typed index graph, versioned originals and reversible patches. Applicable to both projects.
- [Architecture layers](ARCHITECTURE_LAYERS.md): shared core, optional reusable Tool capabilities, and business expansions.

Each experiment keeps its own denominator, baseline, query conditions and outcome categories. Never add repeated runs, different methods or historical samples together. The benchmark results answer particular engineering questions, not universal claims about symbolic or neural systems.

## What to look for

1. In Project 1, registered field relationships are directed and scoped. A candidate retrieved by similarity is not a confirmed business relationship. In the 900-scope reference-frame experiment, the mean authorized candidates for resolved requests shrank from 13.229 to 1.375. Among 180 genuinely multi-candidate requests, scoped MiniLM top-1 improved from 73 to 105, but all remained suggestions until independently confirmed. A corrupted incoming slot can still make even correct set operations produce the wrong relation. Re-derive explicit slots from the preserved request, validate their provenance and version, and stop on conflicting or insufficient evidence. In a separate 3,000-query local timing fixture, verified unique/denied requests skipped neural encoding; decisions matched the always-encode control, with 17.77 s vs 5.46 s measured. This is not a production speed guarantee.
2. In Project 2, the source observation, semantic mapping, current business calculation, and historical scoring each need their own evidence and acceptance conditions. Missing data that affects booking must not improperly prevent independent classification. A score adjustment is not permission to rewrite a booking. The four-stage 3,600-document experiment used actual registered Graph/MainGuide and a read-only synthetic SQLite calculation with simulated receipts; it did not perform real image OCR or production writes.
3. Both experiments deliberately preserve the open-system boundary: when the original knowledge and all internal checks share the same coherent but false interpretation, independent truth cannot be inferred by checking it again. Record the originating evidence and the current state, and revise the affected scope when new external evidence arrives.

## Reproduction

Start with core regression tests:

~~~sh
python -B -m unittest discover -s prototype -p "test_*.py"
~~~

Then follow the two expansion READMEs above. Optional neural comparison dependencies and model artifacts are distinct from the standard-library core. Do not add the optional dependencies to core installation or claim universal production correctness.

## 中文导读

两个资料片是各自独立的求职作品/研究案例，不合并指标或业务语义。项目一登记表、字段、关系方向、范围和适用条件，求出相对最小最全的候选；项目二依据流程节点分别登记原始取数、身份及用途、业务归类、入账计算与评分例外。共享的本体提供图、Guide 编排和检查机制，实验只登记或调用既有机制。多变量约束保留各自的条件及来源，可等价编码为布尔集合/矩阵；向量权重用于候选探索，不替代业务约束和外部证据。

三个关键边界：未知不等于否认；局部修订不等于所有索引应该重新编码；内部一致性不等于外部真实性。独立证据的缺失必须显式报告。