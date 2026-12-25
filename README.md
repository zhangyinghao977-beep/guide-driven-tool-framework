# Guide-Driven Tool Framework

**指南驱动工具框架 · Architecture draft**

## Quick start / 最短入口

**Four files to review / 四个核心文件：**

1. [`prototype/framework.py`](prototype/framework.py) — MainGuide dispatcher, outcomes, exception paths and cleanup.
2. [`prototype/query_graph_v3.json`](prototype/query_graph_v3.json) — registered knowledge, field usage, relations and Guide/Tool links.
3. [`high_review_guide.json`](benchmarks/reference_frames/20261224/ocr_query/high_review_guide.json) — business-authored composition of OCR, query and comparison adapters.
4. [`20261224/README.md`](benchmarks/reference_frames/20261224/README.md) — evidence, counterexamples, reproduction and limitations.

**One-command verification / 一条命令（Python 3.10+，标准库）：**

```bash
python benchmarks/reference_frames/20261224/run.py hot_scope_check
```

Four tests cover a 54,000-source fixture, 32 identical access results,
registered empty scopes, and rejection of 10,000 unknown keys without index
mutation. The [CI workflow](.github/workflows/ci.yml) runs this check and the
core regression suite. These are synthetic mechanism tests, not production
security or performance guarantees.

A model-independent tool architecture that describes normal operations, their inputs and outputs, validation rules, exception handling, and escalation paths through a MainGuide and domain-specific SubGuides.

本项目研究一种通用工具架构：通过主指南与子指南组织业务流程，使不确定的逻辑或模型可以参与业务判断，但不能自行改变操作权限、业务规则或验证结果。

> Status / 状态：初始架构设计稿。已包含可运行的最小原型（见第 7 节），已登记合成与公开数据诊断，尚无生产验证、生产性能基准或安全认证。

**English review:** [Technical checklist, evidence and roadmap](docs/ENGLISH_CHECKLIST.md).

**最新实验 / Latest evidence:** [2026-12-25: registered composition, field usage and independent verification](benchmarks/reference_frames/20261225/README.md)；[2026-12-24: 参考系、局部重建、DLC 与跨 Tool 编排](benchmarks/reference_frames/20261224/README.md)。各组独立合成实验，不累计历史分母。

Earlier: [分项回执与跨个体继承 / Item receipt reuse](docs/ITEM_RECEIPT_REUSE.md).

## 1. Architecture / 架构

| Component | Responsibility / 职责 |
| --- | --- |
| Knowledge repository（知识库） | 登记业务定义、词条、关系、适用条件、来源、版本及流程知识，其中包括 MainGuide 和 SubGuide。 |
| MainGuide（主指南，知识库中的流程知识） | 登记通用操作节点、预期输入输出、节点间的转换及异常处理路径。不是运行时执行器。 |
| SubGuide（子指南，知识库中的场景知识） | 登记场景专属语义、条件、约束、校验及处理路径。不是业务实现本身。 |
| Runtime / dispatcher（运行时调度器） | 读取、解释并执行已登记的指南，调用获准的操作组件，依据结果选择下一节点。 |
| Prepare | 按当前请求、业务场景与授权范围组织逻辑所需的材料，必要时返回待确认事项。 |
| Logic（逻辑） | 理解需求、选择或提出操作方案；不自行授予权限，也不替代执行验证。 |
| Inspect | 独立检查方案、必要条件、业务约束和权限；拒绝不满足条件的方案。 |
| Execution and receipt（执行与回执） | 在规定条件下执行获准操作，返回有明确含义的执行状态或异常回执。 |

```mermaid
flowchart TD
    subgraph K[Knowledge repository / 知识库]
        M[MainGuide / 主指南]
        S[SubGuide / 子指南]
        B[Definitions and relations / 业务定义与关系]
    end
    R[Request / 请求] --> D[Runtime dispatcher / 运行时调度器]
    M --> D
    S --> D
    B --> P[Prepare]
    M --> P
    S --> P
    B --> I[Inspect]
    M --> I
    S --> I
    D --> P
    P --> L[Logic / 逻辑]
    L --> I
    I -->|Accepted / 通过| A[Independent access check / 独立权限检查]
    A -->|Authorized / 获准| E[Execution / 执行]
    I -->|Needs clarification / 待确认| C[Clarify or review / 确认或复核]
    A -->|Denied / 拒绝| H[Exception or denial path / 异常或拒绝]
    E -->|Verified outcome / 已核验| O[Receipt / 回执]
    E -->|Exception or unknown / 异常或未知| H
    C --> D
    H --> F[Defined follow-up or human handoff / 后续处理或人工接管]
```

以上是流程结构示意。具体操作可以有其他节点、分支或循环，不要求所有业务都经过完全相同的步骤。

## 2. Operation nodes / 操作节点

每个操作节点应当明确：

- 输入及其必要条件；
- 正常输出及其含义；
- 业务失败与异常状态对应的处理路径（类似 `catch/except`）；
- 无论正常或异常都需要完成的收尾工作（类似 `finally`）；
- 进入后继节点、等待复核或交接给负责角色的条件。

异常处理也是流程的一部分。工具可以无法完成某项业务，但不应该将未知结果伪装成成功或失败。在外部操作没有取得业务回执时，记录调度异常，按指南进行核验、交接或终止本次自动调度；只有具有足够证据时，才确认实际业务结果。

线下处理同样能登记为后续节点，包括责任角色、必要证据与恢复条件。未知问题并不意味着已经存在自动解决方案。

## 3. Knowledge and retrieval / 知识与检索

MainGuide、SubGuide 与业务定义、关系等共同登记在知识库；运行时读取这些知识并组织操作。建议将知识的登记与检索实现分离：

- 知识定义、来源、适用条件和版本是权威记录。
- 符号索引与相似性检索是访问权威记录的不同途径。索引候选并不自动成为已经验证的事实或规则。
- Prepare 与 Inspect 能引用同一版本的业务语义，同时各自执行自己的职责。
- 索引、检索结果、诊断以及回执只向具有相应权限的主体提供，不因检索命中就获得新的数据权限。

知识库与个体的记忆库可以共享原文登记和索引机制，但职责不同：记忆记录经历，知识表达在特定条件下由经验归纳出的关系或规则。两者的详细共享接口、检索融合、发布与版本管理仍需单独设计。

## 4. Primary example / 主案例：虚构图书借阅数据查询

数据查询具有天然可检查的表、字段、关联与业务口径，适合作为框架的第一个完整演示场景。

### 表结构与关系

```mermaid
erDiagram
    BOOKS ||--o{ LOANS : "borrowed as"
    BOOKS {
        integer book_id PK
        text title
        text category
    }
    LOANS {
        integer loan_id PK
        integer book_id FK
        text branch
        text month
        text member_id
    }
```

- `loans` 是借阅事件表；`books` 是图书目录。按类别汇总时需要已登记的多对一关联 `loans.book_id → books.book_id`。
- “借阅笔数”和“不同图书数”是不同口径；“借阅”本身有歧义，不允许仅按候选顺序选择。
- 月份是查询的必要条件。分馆访问范围由服务端授权决定；会员标识不对查询计划开放。

### 知识、运行时与数据的分离

| 层 | 本示例中的实际承载 |
| --- | --- |
| 知识库 | [query_knowledge.json](prototype/query_knowledge.json)：表字段、关系与基数、指标、维度、符号索引、MainGuide、SubGuide 与发布版本。 |
| Prepare / Inspect | 客户端与服务端共用的符号定位、工单确认和版本核验函数。 |
| 服务端权限 | 基础字段范围、分馆行范围、场景允许的指标及维度、禁止与必须条件；逻辑提案不能扩大权限。 |
| 逻辑与执行 | 提案是结构化计划，服务端独立重验，再由封闭的编译器生成带参数的 SQL。 |
| 运行时 | 读取知识库中的 MainGuide 节点及转移关系，绑定运行组件，并记录真实执行状态。 |
| 数据库与审计 | SQLite 内存库执行查询；内部审计记录 question ID、定义版本、决策及 SQL 模板，不保留结果行。 |

### 按已登记口径执行查询

例如：查询 2026 年 1 月按类别分组的借阅笔数。

```text
原始请求 → 符号定位 → 确认工单及知识版本
→ 服务端重验工单 → 独立验权 → 受约束的计划提案
→ 核验计划和关联 → 编译并执行 SQL → 交付结果与内部审计
```

| 虚构身份与需求 | 结果 |
| --- | --- |
| Analyst，按类别统计借阅笔数 | Fiction: 3、Science: 2 |
| North reader，按分馆统计借阅笔数 | North: 3（权限范围内） |
| North reader，按类别统计 | DENIED（不返回数据结果） |
| Analyst，仅指定含糊的“借阅”指标 | NEEDS_CLARIFICATION（不执行） |

另有 [设备预约对照](prototype/reservation.py) 作为不同类型操作的最小演示；它不代替数据查询主案例。

## 5. Generality and validation / 通用性与验证

框架的通用性需要通过不同业务场景验证，而不只是流程图相似。建议测试：

- 在保持 MainGuide 合同不变时，通过替换 SubGuide 和实际操作实现接入新业务。
- 不符合权限或业务条件的方案不能因为模型建议而执行。
- 同一知识定义可供 Prepare 与 Inspect 独立引用与验证。
- 正常、异常、待确认及未核验的执行结果具有明确的处理路径。
- 不同业务的检索、执行、回执和交接过程可分别验收。

上述为待验证设计目标，不是已完成的实验结论。

## 6. Project scope / 项目范围

This repository focuses on the tool side, not the architecture of the individual agent. A tool defines how a business operation is performed and constrained; the individual agent decides when and how to use it within the applicable conditions.

本仓库只讨论通用设计与虚构示例，不包含实际企业业务数据、专有实现或内部规则。知识库详细架构及更完整的实现和测试案例将在明确边界后逐步补充。

## 7. Runnable prototype / 可运行原型

Python 3.10+，仅使用标准库。在仓库根目录运行：

```bash
cd prototype
python3 graph_query.py
python3 data_query.py
python3 reservation.py
python3 -m unittest -v test_graph_query test_data_query test_framework
```

| File | Role |
| --- | --- |
| [prototype/query_knowledge.json](prototype/query_knowledge.json) | 数据查询的独立知识登记样例，含表结构、关系、符号索引和两类 Guide。 |
| [prototype/data_query.py](prototype/data_query.py) | 数据查询客户端／服务端、共享 Prepare/Inspect、执行与内部审计。 |
| [prototype/test_data_query.py](prototype/test_data_query.py) | 21 项数据查询测试。 |
| [prototype/framework.py](prototype/framework.py) | 通用 MainGuide 调度器：节点、结果到后继节点的映射、异常类型到结果的映射、finally 收尾、终端回执与有界运行；另提供可复用的五节点 MainGuide 模板。 |
| [prototype/reservation.py](prototype/reservation.py) | 虚构设备预约 SubGuide：同一不可变规则供 Prepare / Inspect 使用，模拟逻辑提出方案，SQLite 内存数据库真实执行新增、冲突检查与回执查询。 |
| [prototype/test_framework.py](prototype/test_framework.py) | 16 项自动测试，含同一 MainGuide 模板的只读目录对照与独立流程。 |

预约演示会输出正常确认、拒绝、冲突、调度异常四组结构化回执。测试还包括缺少必要输入、错误的模型提案（脚本模拟）、同操作号重复请求、操作号关联不同需求、模拟超时发生在写入前或写入后、无回执后的单独核验、finally 执行、未定义结果及步数上限。

预约及通用执行器原型：16 项全部通过。SQLite 使用内存库，无真实预约、外部 API、网络连接或模型调用。超时测试为人工注入异常，不是 TCP 实测。原型仅验证这些具体分支；传入身份为测试数据，尚不具备生产身份认证、访问隔离、跨进程持久化、并发验收或实际 MCP 集成。示例输出的节点轨迹为调试信息，实际交付时需要按权限裁剪，不能直接当作所有调用者可见的回执。预约原型的知识仍以固定规则对象与 Python 模板表示；数据查询原型则已演示从独立 JSON 知识登记中读取 MainGuide、绑定运行时组件，并读取 SubGuide、符号索引、表和关系定义。数据查询的 21 项测试全部通过，包括关联汇总、去重口径区别、歧义澄清、基础与场景权限、冲突规则、版本校验、篡改计划拒绝、无默认汇总限行及零结果与拒绝的区分。两个案例均仅使用虚构资料。数据查询使用封闭的结构化 SQL 计划和参数化编译器，并非任意 SQL 的 AST 解析器；权限身份由测试夹具提供，并未实际接入用户认证。双路检索、跨部门知识版本发布、完整 SQL AST 审查及生产 MCP 接入仍未实现。

## 8. Knowledge index graph / 知识索引图（v2）

本阶段将数据查询的知识进一步拆成独立、可引用的对象。v1 平面知识登记仍保留作为阶段基线，v2 使用新的独立知识快照。

- [query_graph_v2.json](prototype/query_graph_v2.json)：表、字段、指标、维度、谓词、JOIN、场景、Guide 与 Tool 的对象登记，以及具有类型和方向的关联。
- [graph_query.py](prototype/graph_query.py)：构建正反向索引，按明确的关系类型展开必要依赖，读取 Guide 后绑定 Tool，并执行受约束的查询。
- [test_graph_query.py](prototype/test_graph_query.py)：21 项独立用例，包含字段规则消融、JOIN 的 ON 条件、权限、冲突、版本和 Guide/Tool 合同。

### 字段用法与 JOIN 是知识，不是 Guide 的内部指令

```mermaid
flowchart TD
    T[metric.returned_count] -->|uses_field| F[field.loans.returned_at]
    F -->|belongs_to| L[table.loans]
    F -->|requires_rule| R[rule.returned_status]
    R -->|predicate_field| S[field.loans.status]
    C[dimension.category] -->|requires_join| J[join.loan_book]
    J -->|join_left| LK[field.loans.book_id]
    J -->|join_right| BK[field.books.book_id]
    J -->|requires_rule| O[rule.active_book]
    O -->|predicate_field| BF[field.books.active]
```

实例：用户请求“归还笔数”时，并未说出 `status`，但沿指标 → 字段 → 必要规则 → 相关字段的路径，会得到 `status = 'returned'`。纯符号依赖展开形成工单需要的材料；编译器从这些引用生成参数化 WHERE 条件。选择类别维度时则沿关联找到两表 JOIN 键和独立的 ON 规则。

实际合成数据对照：六条借阅记录中，2026 年 1 月内有三笔已归还；一笔已取消的记录仍有归还时间。归还条件有效时计数 3；测试中单独移除字段到该规则的关系后计数 4。修改 JOIN 的 ON 条件同样影响结果。这里的移除或修改仅存在于隔离测试快照，不修改已登记知识原文。

过滤规则所依赖的字段同样进入权限核查。不能只看用户点名的输出字段，也不能让提案随意省略必须的规则。

### Guide / Tool 双向挂钩

```mermaid
flowchart LR
    M[guide.query.main] -->|includes| S[guide.query.execute]
    M -->|calls| P[tool.prepare]
    M -->|calls| I[tool.inspect]
    S -->|calls| A[tool.access]
    S -->|calls| V[tool.verify]
    I -.->|reverse index| M
    A -.->|reverse index| S
```

Guide 独立登记流程节点、调用的工具引用、正常和异常后继；Tool 独立登记输入键、允许的输出状态及其字段和异常类型。从同一个调用引用派生反向索引，可查询工具被哪些指南直接引用，不需要分别维护两份关系。运行时验证引用、输入、输出合同，再调用实现；不匹配不得视为成功。MainGuide 包含一个可单独登记的执行 SubGuide。

### 验证边界

v2 仍是虚构目录的单进程演示，不具备生产身份认证、真正的多部门知识发布与撤权、任意 SQL AST 审查或真实 RAG。图谱、规则与工具绑定由可信发布方登记；原型不提供任意编辑接口、签名验证、原文版本底账或自动抽象学习。这些仍是后续独立研究问题。对外回执与内部审计分别处理，演示中的目录信息仅是公开虚构样本。

v2 新增 21 项通过的测试；与既有 37 项一起验证该阶段原型，不代表真实企业环境的全面验收。

## 9. Extended scenarios / 拓展场景

v3 保留 v1/v2 查询知识快照和测试基线，增加一个三表查询场景，同时把单据文字路由与预约接入相同的知识图、Guide/Tool 合同和运行时。三个场景的业务规则与具体处理函数保持独立。

### 9.1 三表关联与组合条件

新增 `loan_notes`（借阅附属记录）：一笔借阅可能有多条催还记录。要统计“曾催还的借阅笔数”，子表只提供存在性证据，而不是扩展借阅记录的汇总粒度。

- [query_graph_v3.json](prototype/query_graph_v3.json)：登记第三张表、催还状态谓词、一对多存在性关联及新增指标。
- [query_extensions.py](prototype/query_extensions.py)：通过已有的 QueryService 和已登记 Guide 运行新的业务场景。
- [test_query_extensions.py](prototype/test_query_extensions.py)：11 项用例，包含一对多、复合 WHERE / ON / EXISTS、必要字段被禁止、跨表权限和错误关联策略拒绝。

虚构样本的实际结果：

| 查询 | 结果 |
| --- | --- |
| 曾催还的借阅笔数 | 3（普通直接 JOIN 会得到 5） |
| 曾催还且归还的借阅笔数 | 2（同时使用字段状态规则和存在性关联） |
| 上一指标按有效图书类别分组 | Fiction: 1（同时应用三张表的规则） |
| 仅 North 分馆、可访问催还证据 | 2 |
| 分馆读者无催还表权限 | DENIED |

选择 EXISTS 仅表示此情景的特定语义，并不等于禁止所有一对多 JOIN。不支持或无法证明符合粒度的关联必须停止执行。新增附属记录不会自动获得新的权限，也不会重复统计父记录。

### 9.2 单据文本 → Category

[routing_knowledge.json](prototype/routing_knowledge.json) 独立登记类别、证据短语、适用字段、映射关系以及两类 Guide。[routing_example.py](prototype/routing_example.py) 的输入是虚构的、已经提取出的文字行，不运行 OCR 或模型。

- ItemName 中的 “Laptop charger” 与 Description 中的 “Power adapter” 通过已登记关系指向同一类别。
- “Book repair” 与 “Device repair” 映射为不同类别，即使表面文字极其相似。
- 两个不同字段中的 “Laptop” 与 “charger” 不拼接为完整证据；缺证据、类别冲突或提案不符时转入复核。
- 输出止于带原文范围指针的类别建议，不记账、不派发真实业务。

### 9.3 预约的 Guide / Tool 复用

[reservation_guide.json](prototype/reservation_guide.json) 登记预约流程及工具合同；[registered_reservation.py](prototype/registered_reservation.py) 把既有预约业务处理函数挂到登记的工具引用。正常、异常和 finally 清理工具均有明确引用，可从工具反查使用它的 Guide。

实际合成预约成功、模拟提交后回执丢失、拒绝路径复用原有数据库处理逻辑。执行及异常状态不等于业务已经成功或失败，另外提供核验入口。

### 9.4 试跑与证据范围

```bash
cd prototype
python3 query_extensions.py
python3 routing_example.py
python3 registered_reservation.py
python3 -m unittest test_query_extensions test_cross_tool_extensions test_graph_query test_data_query test_framework
```

本阶段新增 23 项测试，与既有 58 项一起运行。当前合成原型的验证共 81 项。独立相似性模型、实际 OCR、真实 MCP 服务、并发及生产安全性均未验证，跨工具复用的证据仅限这个共享运行时、引用机制及这些独立的业务适配器。

## 10. Automatic scenario integration / 新场景自动接入

与新增 Python 示例不同，本阶段的验收要求是：**保持运行中的 Host、调度器及现有工具实现不变，仅加入一份已经发布的场景登记，即可让原本无法识别的场景进入既有查询流程。**

- [scenario_registry.py](prototype/scenario_registry.py)：发现已发布场景文件，构建完整候选知识图、更新索引、核对 Guide 与已登记工具绑定，再一次性替换进程内工作快照。无效登记不会影响上一个有效快照。
- [published_scenes/00_monthly.json](prototype/published_scenes/00_monthly.json)：基础场景，引用原有月度查询知识。
- [published_scenes/10_north_returns.json](prototype/published_scenes/10_north_returns.json)：新增“北馆归还核对”场景，仅声明已有指标、维度、Guide 及独立的 North 分馆条件，复用已有查询能力。
- [test_scene_registry.py](prototype/test_scene_registry.py)：17 项自动接入、隔离与执行边界测试。

```mermaid
flowchart TD
    A[Published scenario declaration / 已发布场景] --> B[Discover and validate / 发现与检查]
    B --> C[Candidate knowledge graph / 候选知识图]
    C --> D[Validate Guide and registered Tool bindings / 核验引用]
    D -->|Valid / 通过| E[Activate snapshot and symbolic index / 生效]
    D -->|Invalid / 拒绝| F[Keep previous working snapshot / 保留上一版本]
    E --> G[Resolve authorized scenario / 定位授权场景]
    G --> H[Existing tool runtime / 既有运行时]
    H --> I[Independent execution check / 独立执行检查]
```

### 同一进程中的实测

```bash
cd prototype
python3 scenario_registry.py
python3 -m unittest test_scene_registry test_query_extensions test_cross_tool_extensions test_graph_query test_data_query test_framework
```

在一个临时的已发布目录中，先运行只有基础场景的 Host，再复制新增的 JSON 文件进去，不重启 Host、不重写已有 Tool 实现、不手动改路由表。Host 下次接到查询时自动发现有效登记。

| 时间 | 请求 | 实际输出 |
| --- | --- | --- |
| 新场景登记前 | 月度借阅查询 / 归还笔数 | CONFIRMED，3 |
| 新场景登记前 | 北馆归还核对 / 归还笔数 | NOT_AVAILABLE |
| 加入一份场景 JSON 后 | 北馆归还核对 / 归还笔数 | CONFIRMED，1 |
| 加入后 | 相同的原月度查询 | CONFIRMED，3 |

新登记不能覆盖原有知识对象或重写其既有关系，允许从新增对象引用原来的知识；场景索引有歧义时不擅自决定；未登记的执行能力不得自动运行。场景发现并不意味着新授权：独立于场景声明的能力授权、字段及行范围权限仍然生效。即使新增 Guide 跳过前置检查，查询执行入口也必须独立验证计划和授权；没有真实结果不得回报成功。

本例仅测试**已存在能力内的声明式扩展**。真正新增一种操作能力，仍须先登记、实现并验收对应 Tool。注册器本身现在只接入已有的图书查询能力；另外两类业务在第 9 节分别演示同源运行时，尚未统一到此自动场景注册器。示例使用受信任目录中的 JSON，不实现真实审批、签名、并发发布、身份认证或 RAG。每次 dispatch 扫描目录、内容未变时复用快照；版本指纹当前覆盖整个目录，旧工单可能因全局版本切换要求重验。后续可研究增量更新、局部版本依赖和真实发布授权。

本阶段 17 项测试与既有 81 项共同运行，共 98 项通过；自声明的生产级能力不在此验收结论之内。

## 11. Minimal cross-capability loop / 跨 Tool 能力最小闭环

第 10 节已验证同一种能力内的场景登记。此阶段再推进一步：**Host 不需要认识数据查询、文字路由、预约或新工具的业务概念；它只认识统一的能力登记、知识目录、Guide/Tool 合同、授权、运行会话及回执。**

```mermaid
flowchart LR
    A[Trusted tool binding / 可信工具登记] --> V[Validate bindings and contracts / 核验引用]
    B[Published scene and knowledge / 场景和知识发布] --> V
    V --> P[Activate snapshot / 生效并登记回执]
    P --> I[Authorized scene lookup / 授权场景定位]
    I --> S[Session / 运行会话]
    S --> G[Common MainGuide runtime / 公共调度器]
    G --> R[Public receipt / 对外回执]
    G --> U[Internal audit / 内部记录]
```

### 通用接口与已有适配器

| 文件 | 职责 |
| --- | --- |
| [unified_host.py](prototype/unified_host.py) | RuntimeRegistry 登记独立能力及工具绑定合同；Publications 自动读取可信场景及目录、检查合同后激活快照；UnifiedHost 从授权场景定位到运行会话，使用公共 Guide 调度器执行并交付回执。 |
| [capability_adapters.py](prototype/capability_adapters.py) | 分别提供查询、单据文本路由、预约三种业务的工具绑定及结果核验，复用原有实现。 |
| [unified_scenes/](prototype/unified_scenes/) | 已发布场景声明，引用独立知识目录、Guide 与能力标识，不包含可执行 Python。 |
| [carton_tool.py](prototype/carton_tool.py) | 新增纸箱数量换算能力，独立实现和登记。 |
| [carton_knowledge.json](prototype/carton_knowledge.json) | 独立的换算知识、Tool 合同与 Guide。 |
| [demo_unified.py](prototype/demo_unified.py) / [test_unified_host.py](prototype/test_unified_host.py) | 同一 Host 跨能力运行及第四种能力热接入的可复跑演示与 14 项独立验收。 |

验收步骤：

```bash
cd prototype
python3 demo_unified.py
python3 -m unittest test_unified_host test_scene_registry test_query_extensions test_cross_tool_extensions test_graph_query test_data_query test_framework
```

同一 Host 进程实测：

| 请求或变化 | 实际结果 |
| --- | --- |
| 月度借阅查询 | CONFIRMED，3 笔 |
| 单据类别建议（已提取的虚构文字） | SUGGESTED，匹配到类别及证据位置 |
| 虚构设备预约 | CONFIRMED |
| 未登记的第四种能力 | NOT_AVAILABLE |
| 仅发布纸箱换算场景，未登记 Tool | NOT_AVAILABLE；上一有效快照保留 |
| 独立登记纸箱换算 Tool 后（同一 Host） | CONFIRMED，3 箱 = 36 件 |
| 再查询原月度借阅场景 | CONFIRMED，3 笔 |

新的可执行能力通过可信注册接口注入其实现，不需要修改 Host 或 MainGuide 调度器；场景声明本身不会加载任意 Python、不会创建工具权限。可信能力登记、场景发布及调用者授权是三条独立的条件。内部保留能力注册、快照生效／拒绝、工作流执行的回执；不把失败诊断直接暴露给调用者，也不将真实业务结果写入公共审计。

本版本是运行闭环的最小合成原型：登记已实现的 Tool、发布场景、自动发现与绑定、按知识及 Guide 执行、确认与交付、留存记录。它不是自动生成任意新代码或自行授权的系统。当前适配器与知识目录来自本项目公开的虚构样例，注册和发布在单进程受信任环境模拟；未接真实 MCP、OCR、RAG、身份认证、并发/分布式发布或经验自动抽象。登记回执当前保存在内存，尚未接入不可变长期记忆底账。

在既有 98 项基础上新增 14 项测试，共 112 项通过。


## 12. Symbolic table-candidate index graphs / 最小最全

See [semantic bitmap implementation and validation](benchmarks/reference_frames/TABLE_CONSTRAINTS.md).
The authoritative registered field symbols, table ownership, scenario scope and
JOIN rules remain in the knowledge graph. Derived bitmap posting graphs
represent sets of registered objects; AND / OR / scoped NOT compute compatible
table candidates without ranking cutoff. Prepare uses the indexed scenario and
meaning intersections; an optional structured `table_constraints` expression
constrains the metric-owning table role. Inspect independently rebuilds the
candidates and the selected plan's field, predicate, JOIN and table closure.
The existing independent access and execution gates are unchanged. A candidate
table is not a grant, and a table filter never discards mandatory related tables.

索引定位索引图，索引图相互约束得到最小最全候选。最小最全是相对于已登记、已知且适用的条件而言；未知条件必须澄清，多个合法口径不能以 Top-K 截断掩盖歧义。


## 13. DLC governance and cross-tool composition

- [DLC / Git-style knowledge governance](docs/DLC_GOVERNANCE.md):
  logic-driven scoped branches, proposed commits, independent checks,
  review and protected publication (design contract, not a completed
  branch manager).
- [Cross-tool receiving review](docs/RECEIVING_COMPOSITION.md):
  a new Guide reuses the existing category and carton capabilities by
  exact registered scene reference, with separate grants and a pinned
  snapshot. It prepares a human review, never claims actual inventory entry.
