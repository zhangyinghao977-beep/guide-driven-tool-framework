# 第四资料片｜双向重建：知识树、索引图与记忆补丁
## Bidirectional knowledge reconstruction and reversible history

**2026-12-30 · 可复现研究资料片**

与[第三资料片：有序演进与局部重建](EXPANSION_03_GOVERNED_KNOWLEDGE.zh.md)配合。第三资料片回答知识如何被多方维护，以及如何确定修改的影响范围；第四资料片回答当原有组织不再合适时，如何借助显式关系重新组织同一批知识而不破坏原始记录。

## 1. 一个知识对象，两种组织方式

| 层次 | 主要职责 | 变化边界 |
|---|---|---|
| 原始记录 | 不可变的经验、观察、文档及当时的证据 | 新的记录追加；旧记录和版本保留 |
| 知识树 | 稳定对象身份、归属与维护责任、父子组织及字段子知识 | 优先选择相对稳定的实体作为主干；组织方式可随参考系改变 |
| 索引图 | 稳定身份到原文及知识地址、明确类型/方向的关联、可达路径 | 局部业务变化更新相关节点与边；可通过现有反向索引定位影响 |
| 视图与补丁 | 针对特定参考系、版本的派生布局或状态变化 | 新的布局与修订生成新版本；不把派生视图当成独立真理 |

树并不适合承担所有关系。一个商品可以同时被当前记账规则和历史复核规则引用，多个规则可以彼此关联。我们保留同一个原始对象和稳定身份，不因挂接到不同流程而复制事实。索引图保留关系，但图也不等于原文。如果索引只有地址与摘要，地址失效时必须报告源不可用；不能从摘要或哈希伪造原始内容。

树的主干应选择在当前参考系下最稳定、变化成本最低的组织对象。这个判断受已有经验和未来变化约束，不保证全局最优。核心概念变更导致全量重建不是失败；重要的是明确影响范围、保留原始证据和可比较的版本。

## 2. 双向转换必须区分三件事

```mermaid
flowchart LR
  S["原文与稳定ID"] --> T["当前知识树：组织与归属"]
  T --> G["类型化索引图：关系、地址、版本"]
  G --> H["历史重建：旧父子边 + 次序 + 原文定位"]
  G --> N["新参考系：登记新的树形投影"]
  H --> S
  N --> V["新树版本：保持语义边与原文身份"]
  P["有序可逆补丁 + 末态"] --> O["逐条反向重建"]
  O --> S
```

1. **恢复历史树**：需要指定历史版本、当时的父子关系和必要顺序，以及仍然可读取的原始记录。只有关联图而没有历史层级元数据时，不能唯一确定哪一棵树是当时的组织方式。
2. **生成新树**：按照显式登记的新参考系选择父子关系。可以选择同一张关联图上的另一种结构，并让稳定的知识身份、原文、维护责任、作用范围和其他关联保持不变。新树不是旧树的历史证明。语义关系中允许出现环；树结构自身必须有明确根、唯一父节点与无环层级。
3. **恢复原始材料**：使用原文地址与校验摘要，或从可信的某一版本沿足够完整、顺序正确的可逆补丁反向还原。如果补丁只记录替换后的值、没有旧值或原文，重复增加补丁并不能弥补已丢失的信息。字段状态恢复也不自动等于原始字节恢复。

欧拉恒等式的讨论在这里只提供一个工程类比：同一数学事实可以有不同表示；我们也可以改变知识表示而保持事实及明确关系。它不构成知识树与索引图能够任意无损转换的数学证明。

## 3. 与第三资料片连接：组织变更不等于知识变更

第三资料片已将商品分类规则 `rule.business.X` 登记为稳定对象；该规则关联商品、内码、费用归组和交付回执。当知识树上将其从商品主干改挂到当前记账流程主干时：

- 如果规则内容、业务参考系、授权和所有语义依赖均保持原样，则变更只是组织，引用仍按稳定身份解析。不能由树的移动自动提升权限或者改写业务规则。
- 如果实际分类规则发生改变，则保留稳定对象身份，同时发布经过审查的新规则版本、原文地址和摘要；根据旧/新索引边定位受影响的分类、内码、归组、交付结果。
- 旧版本能继续被历史记录准确引用。若新证据证明旧定义已不适合当前任务，受影响的执行范围应暂停或切到经过确认的版本，而非伪造回滚或读写授权。

**最小最全是一条范围约束**：组织位置变更与语义内容变更需要使用不同的影响图；未登记依赖或语义含义不明时，不可假设无影响。应度量实际建筑成本（图构建、路径更新、缓存重建、验证、读写成本），而不仅仅减少节点数量。

## 4. 实验与实际观测

本期资料片只使用合成记录和实际 Graph/SQLite，不传入真实企业文件或个体游戏记忆。使用原 Tool 框架的 Graph；不重新建立知识运行时或修改本体。补丁为可逆字节范围替换的研究夹具，不是完整个人记忆系统。三个主要实验分别独立运行。

| 实验 | 本轮观测 |
|---|---|
| 历史树与新参考系投影 | 3,000 个独立域，27,000 条实际 SQLite 原文行、27,000 图节点、24,000 树边、18,000 语义关联。旧树与新树往返分别 3,000/3,000；原文逐字节一致；所有语义关联和维护责任保持。 |
| 稳定身份与路径对照 | 重组织后 9,000 个受影响对象的旧层级路径不能继续直接定位，但同样 9,000 个稳定 ID 引用保持原样。只移动一条规则，变更该规则和一个实例的层级路径，共 2 个。此处只计算路径目标变化，不是增量数据库 I/O 或速度收益。 |
| 知识缺失与错误恢复 | 每类 3,000 个独立夹具，缺父关系、多父、层级环、原文缺失、内容哈希错误均被拒绝。语义关联环与非法层级环分别处理。 |
| 可逆补丁 | 3,000 条各六次有序字节变更，正向再现末态、反向恢复原始字节均 3,000/3,000。缺步骤、错版本/作用域、被篡改的补丁拒绝；3,000 个丢失旧值的负对照表明，追加更多相同补丁不具备唯一可逆性。 |

额外一条实际共用资料片3的控制：[bridge.py](../benchmarks/knowledge_reconstruction/bridge.py) 从原 Graph 取得真实虚构分类规则对象，换树位置后业务输出不变；随后按第三资料片的模拟角色审查发布明确的分类修订，实际同一 Guide 重算对应的五个派生节点，分类 A 变为 New、内码变为 104，历史规则内容仍可读取，不重新访问原始票据数据。该控制是一条本地合成联动实例，不是对所有规则或真实生产发布的证明。

## 5. 复现入口与边界

```sh
python -B benchmarks/knowledge_reconstruction/reconstruct.py --domains 3000 --out reconstruction-rerun.json
python -B benchmarks/knowledge_reconstruction/bridge.py --out bridge-rerun.json
```

[本轮独立观测](../benchmarks/knowledge_reconstruction/recorded.json) · [联动结果](../benchmarks/knowledge_reconstruction/bridge_recorded.json) · [实验说明](../benchmarks/knowledge_reconstruction/README.zh.md)

当前用完整 Graph 构建每个新版本，验证的是投影可恢复性、稳定身份和已登记影响边界，而不是任意知识图的最优主干发现、自动抽象、全量索引增量算法、真实多人治理、长时间并发演化或跨系统恢复。下一步如果研究不同组织结构的长期维护成本，应使用真实的、时间分割的变更历史，冻结候选树，比较同等正确性下的查询、维护与重建总成本；不以模拟中人为选出的主干证明未来永远最佳。

## English summary

The fourth expansion separates historical tree restoration, deliberate re-projection, and original byte recovery. Stable identities and typed graph relations preserve referential meaning when organizational paths change. Exact historical restoration requires retained versioned parent/order metadata and reachable source material; reversible patches need sufficient old and new information, sequence and integrity checks. Combined with Expansion 3, a pure layout change does not rewrite business semantics, while a reviewed semantic change triggers dependency-scoped reconstruction. Both are executable synthetic research controls, not a new core or a claim of autonomous knowledge induction.
