# 旗舰资料片：从业务规则到可替换执行能力

**读者入口：** 一套统一运行时，将虚构多公司发票的授权、材料校验、语义定位、实际查询以及回执串起来。已有运行时被复用，不把每次实验产生的辅助代码变成新本体。

- [为什么这样设计：完整 15 章架构讲解](ARCHITECTURE_TOUR.zh.md)
- [实际接线的前三幕：多公司发票核对](EXPENSE_RECON_READONLY.zh.md)
- [现成开源与疏影 v2 的独立对照](../benchmarks/flagship/comparison/COMPARISON.zh.md)

## 没装可选 DLC 也能运行

Python 3.10+，标准库即可运行当前只读资料片：

```bash
python3 prototype/expense_recon_example.py
python3 -m unittest discover -s prototype -p 'test_*.py' -q
```

同一 Host 的实际父 Guide 经过授权范围、模拟已抽取材料及参考系选择后，调用真实已登记 Query Tool。A 公司一月核对为 159，二月为 98；裸 JOIN 会膨胀至 477。越权、未澄清的黑话和坏材料不执行 SQL。输入是合成抽取字段，并非真正 OCR；核对不做报销、附件写入或付款。

## 可选 DLC：实际接入 WrenAI 执行后端

在不改动知识目录、父/子 Guide、请求 Ledger 和 QueryService 的实际范围 verifier 的条件下，验证是否可以改变执行实现。

```mermaid
flowchart LR
    U["同一个 Host + questionid"] --> G["同一个父 Guide：范围、材料、术语"]
    G --> Q["登记的 Query Tool：Prepare / Inspect / Access / Compile"]
    Q --> V["原独立 SQL scope verifier"]
    V -->|合法| C{"安装时选择执行适配器"}
    V -->|拒绝| STOP["明确拒绝，不执行"]
    C --> N["原数据库执行接口"]
    C --> W["Wren refSql MDL 规划"]
    W --> W2["独立校验：仅透明投影且内层 AST 完全相同"]
    W2 -->|证明成立| D["DuckDB 实际执行 Wren 输出"]
    W2 -->|不能证明| STOP2["显式异常，不执行；不回退绕过"]
    N --> R["同一 Query Tool 回执"]
    D --> R
```

### 真实验证发现的缺口

直接使用 Wren 语义规划器的原生关系计算字段/视图也能正确返回 159（见独立对照），但它会展开出多层预聚合和连接。我们当前独立 verifier 只识别已登记的封闭 SQL 语法，不能证明任意新形状与原计划等价。

因此本次采用**保守可验证的执行 DLC**：原工具负责构造、冻结并独立检验参数化业务 SQL；Wren 原生 SessionContext 接收由该工单衍生的 refSql MDL 模型，返回实际展开 SQL；额外的独立 SQLGlot 检查最多八层仅透明地选择单个 value 列的子查询包装，每层不能增加 WHERE、LIMIT、DISTINCT、连接、计算、其他 SQL 语句或改变列身份。最内层 AST 与已批准 SQL 完全一致，参数数量、原绑定序列保持原样。检查通过才把 **Wren 实际返回的 SQL** 送给 DuckDB。失败不执行，不使用原实现偷偷兜底。真实子场景审计还登记执行后端、canonical SQL、transform 后实际 SQL、验证状态及是否调用数据库（不持久化实际返回的业务结果值）。

这证明「已验证工单的实际执行后端可替换」，**不等于** Wren 原生的任意语义规划器已经通过原工具的独立范围验证，也不声称 SQLGlot 是一般 SQL 等价证明器。对应的负对照保留在代码里。若未来需要原生 MDL 聚合计划作为直接执行权威，必须另做适用语法及严格独立验证机制，不能通过降低门槛得到好看的成功率。

实现：[Wren 执行适配器及实际产物证明](../benchmarks/flagship/wren_execution.py)、[接线及负对照](../benchmarks/flagship/test_wren_switch.py)。资料片安装函数只开放一个可信 Query capability factory 的替换点；声明文件本身不能安装新 Python、改变权限或选择未登记的后端。可选依赖不进入库的标准库默认测试或运行路径。

```bash
# 可选验证环境，不改变默认本体依赖。
python3 -m venv .venv
# activate .venv first
pip install -r benchmarks/flagship/requirements-optional.txt
python benchmarks/flagship/test_wren_switch.py -v
WREN_SWITCH_ARM=native WREN_SWITCH_DOMAINS=3000 python benchmarks/flagship/test_wren_switch.py -k test_physical_scale -v
WREN_SWITCH_ARM=wren WREN_SWITCH_DOMAINS=3000 python benchmarks/flagship/test_wren_switch.py -k test_physical_scale -v
```

这次测试原 Query Tool 与 Wren backend 皆使用同版 DuckDB 及同一生成器（9,000 物理表、126,000 行），每法一个独立 3,000 请求组，12 个情景各 250。每域一个实际 Host 实例；不是把 9,000 张表的所有元数据一次构造成一个知识图。对应同一条实际用户路径，逐个检查同 questionid、权限、状态、金额、实际 SQL 次数及 Wren 产物证明。未确认的写入、真实 OCR、同题续接、知识修订和逐项实际交付仍不在本阶段。

### 本轮实际观测

| 同一个完整只读请求 | 正确请求 | 实际业务 SELECT | 受理执行累计秒 | 整体秒 | 峰值进程 MiB |
|---|---:|---:|---:|---:|---:|
| 原 Query Tool / DuckDB | 3000/3000 | 1500 | 21.302 | 79.476 | 457.97 |
| 原 Query Tool + Wren refSql 执行适配器 / DuckDB | 3000/3000 | 1500 | 41.612 | 92.732 | 546.25 |

这轮实际使用同一业务规则和受理路径。每组 1,500 个停止请求均没有触达业务数据库；6 个实际查询情景各 250 项，包含明确的金额不符结果。所有 Wren 成功执行均记录真实 transform 及独立证明，未发生原执行后端回退。另有小规模独立负对照：改公司条件、投影值、外层过滤、LIMIT、DISTINCT、附加语句或去掉 Wren 包装均拒绝；原 canonical 参数越权在 Wren 调用之前即拒绝。当前 Wren 原生 MDL 展开的复杂语义计划也被该封闭证明器拒绝（并非判定其语义答案错误）。

计时含每次真实受理执行及 adapter 代价；峰值内存包含 DuckDB。标准库回归 205/205，显式可选套件 3/3，非额外的 3,000 个业务请求。结果见 [本轮独立观测](../benchmarks/flagship/wren_switch_recorded.json)。

## 三类对照不可混算

1. 真实旗舰前三幕用标准库 SQLite；12 组各 3,000 规模记录。[原成绩](../benchmarks/reference_frames/20261227/expense_readonly_recorded.json)。
2. 相同实际业务规则下 MainGuide 与 LangGraph 运行器对照，原生 LangGraph 也验证了 checkpoint / interrupt / resume；语义查询子层单独对照 QueryService 与 Wren 原生 MDL view + RLS。每法独立的 3,000 请求、9,000 表；两侧都正确，不等于完整产品或 LLM 竞争结果。[已记录的开源实测与脚本](../benchmarks/flagship/comparison/COMPARISON.zh.md)。
3. 此次实际 Wren 执行 adapter 试验：原 Query Tool 与 Wren backend 均以同一实际受理路径执行，额外验证真实 transform 产物。与上述第 1、2 组不是相同测试条件，不叠加成绩。

## 疏影的后两幕：独立证据，不能另造第二本体

疏影 v2 是独立的五幕模拟，原 7 项测试在我们的复核中再次全部通过，原始 results.json 精确复现；15 类独立反例观察各 3,000 个新小夹具的结果再次与原记录完全一致（记录文件 SHA256 `a0e5000256aec181000635230ed46318a6110b9f87e91cbecdff2fe9a85ead5d`，不保存第二份重复结果、不叠加重复次数）。

它的好处：真实把授权回执传入查询、拒绝 NaN、版本和目标绑定回执、错哈希拒绝、同 scope 过期提交拒绝。仍应将同题续接的权限分轴、原始知识版本留存和同一 questionid 下多项合法外部操作等合同明确化。参见 [v2 复核报告与源 ZIP 摘要](../benchmarks/flagship/comparison/COMPARISON.zh.md#一疏影-v2多数旧反例已修复)。原始独立模拟源码不复制为 installable base，本公开仓保存复核说明、结果与可对用户提供的原始 ZIP 复跑的脚本；原附件由作者/用户提供。以后把确认适用于多业务的能力提升到现有通用 Ledger 和 Guide，真实实现后才宣称第四、第五幕已接线。

无需 V2 ZIP 也可直接运行公开主线已有的 [逐项证据实验](ITEM_RECEIPT_REUSE.md)、[请求生命周期](ARCHITECTURE_LAYERS.md#request-lifecycle) 和独立恢复负对照：

```bash
python3 -m unittest discover -s prototype -p test_item_receipts.py -v
python3 -m unittest discover -s prototype -p test_request_lifecycle.py -v
python3 benchmarks/run.py new_directions
```
这些是已经存在的机制/反例，不是宣称 V2 后两幕已完成同一业务端到端接线。

下一步不是为证明自己强而把所有开源工具重写一遍，而是通过明确的 Tool/Guide/知识与实际执行合同，把可以复用的已有能力接进来，并且保持可以独立检查的失败边界。
