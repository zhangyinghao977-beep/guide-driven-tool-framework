# 旗舰业务资料片：多公司发票核对，只读前三幕

从 [架构讲解大资料片](ARCHITECTURE_TOUR.zh.md) 的故事到真实接线。不是一个新的执行引擎，不复制知识库、授权系统、FSM 或回执日志。本例复用当前的 UnifiedHost、Graph、MainGuide、QueryService、独立 SQL scope verifier 和 RequestLedger。与历史上不同业务的隔离演示明确区分。

## 业务合同

虚构的月度核对单包含公司、月份、申报合计、抽取置信度与盖章/模糊标记。输入是结构化合成抽取材料；置信度/材料本身不是生产 OCR 的独立证据。只读查询核对有无已登记凭据的过账单据；不报销、付款、写附件或更新数据。

- Company A/B 各有 summary（过账金额）与 reconcile（有合规附件及审核的过账金额）两种显式作用域。每个作用域对应一条独立的内部场景地址及能力授权；不把公司、操作分别取并集再做笛卡尔积。一个角色可持有 A×reconcile、B×summary，却没有 A×summary 或 B×reconcile。公司条件最终绑定至现有 QueryService 的独立 Grant（历史通用字段名 branches 在本资料片中承载 company 值）。
- 准确读取的月度材料先经过类型、有限值/区间、公司与月份检查，不确定或错误材料停止。用户提出黑话「有效金额」，必须结合已授权的参考系确认确切已登记 metric 标识。没有范围选择且两个有权范围语义不同，明确暂停；不把所有团队原文、未授权范围或证据暴露给调用者。
- 真实 SQL 使用两个独立、显式登记的 EXISTS：发票须有 receipt 附件及 accepted 审核。相似关系或共同表名不产生授权。普通裸 JOIN 会产生扇出；本例符合支持的有限语法，不声称能任意 n 表/n 层嵌套查询。A 公司 2026-01 两张合格单据金额 100+59=159，普通 JOIN 三倍成为 477；2026-02 两张合格单据 61+37=98。B 公司另有不同总额作为范围干扰。
- 本次实际查到的授权结果与提取的申报金额不一致，返回 NEEDS_REVIEW/TOTAL_MISMATCH。输出结果仅为本次只读核对；不会未经授权修改知识或外部数据库。

```mermaid
flowchart TD
    U["客户提交需求和抽取材料"] --> B["Host.begin：服务端分发 questionid"]
    B --> P["父 MainGuide：scope/授权知识投影"]
    P -->|授权 scope| X["extract：核对结构/有限值/公司与月份"]
    P -->|未选范围/黑话冲突| H["PAUSED：等澄清"]
    P -->|无授权| D["DENIED：0 业务 SQL"]
    X -->|合格| R["SubGuide：按 scope 登记知识解析 alias → metric"]
    X -->|错误材料| D2["NEEDS_REVIEW 或 DENIED：0 业务 SQL"]
    R -->|唯一合法 metric| C["同 Host 固定快照，可信地址调用内部 query 子场景"]
    R -->|未知或歧义| H
    C --> A["原 Query Tool：Prepare / Inspect / 正式 Access Check"]
    A -->|授权| V["原 SQL compiler / 独立 verifier / Execute"]
    A -->|拒绝| D
    V --> T["父 Guide 比对已确认查询回执和申报总额"]
    T -->|匹配| S["CONFIRMED：只读核对"]
    T -->|不匹配| M["NEEDS_REVIEW：解释实际值"]
```

父/子使用同一个已受理的 questionid（不是第二次 begin），内部审计以场景地址区别记录。它们引用同一已登记 catalog；现有发布实现按能力/目录生成封存 Graph 视图，尚未优化为所有能力共享同一个内存 Graph 实例，不应宣称没有额外内存成本。父流程只用步骤产出的 scope、extracted month 和 metric ID 构造子载荷；传入原工单的额外字段不能替换已选择的 child scene/Grant/计划。子场景必须同一注册 catalog、release 与固定发布快照。查询正式访问检查重新读取对应能力授权；不把 Prepare 的许可当作执行授权。单进程中预检后、正式检查前撤权阻断；正式授权固定后撤权遵守现有规则，允许此次只读操作，下一个请求拒绝。

## 唯一上提的本体机制：场景入口可见性

这个业务接线暴露出 **内部子场景也可能被普通用户直接按 alias 请求** 的通用问题：原先所有已发布且获能力授权的场景均可通过外部搜索命中，允许跳过父 Guide 的流程。

本体 [unified_host.py](../prototype/unified_host.py) 增加声明 `visibility: "internal"`（默认 public、兼容原所有旧场景）。普通 begin/dispatch 的场景匹配排除内部入口；已注册、可信父 adapter 仍可调用 `dispatch_pinned` 的确切 scene_id，并继续验证能力授权及固定快照。它不是 Python 进程沙箱，也不是新的授权集合，不能保护泄露给外部的可信内部 API。生产 API 仍应只暴露受信任的公共请求入口。

此通用机制在原先已存在的 receiving 资料片上另行验证：直接请求内部分类子场景被拒绝，已有收货 Guide 仍可调用它；撤掉子场景授权后，父流程停止。新发票资料片没有复制 dispatcher，也不用把 company/action 写入本体。四个明确 scope 借用已有 capability ID 与原精确数据范围；若组合数扩大，可再论证通用多维元组压缩，不能由这个有限样例推出任意规模的策略成本。

## 复现与边界

```bash
python3 prototype/expense_recon_example.py
python3 -m unittest discover -s prototype -p test_expense_recon.py -v
EXPENSE_DOMAINS=3000 python3 -m unittest discover -s prototype -p test_expense_recon.py -v
python3 -m unittest discover -s prototype -p 'test_*.py' -q
```

[资料片知识与显式关系](../prototype/expense_recon_knowledge.json) · [能力安装及父/子流程 adapter](../prototype/expense_recon_example.py) · [独立业务期望和负对照](../prototype/test_expense_recon.py)。

规模测试生成同一真实 SQLite 数据库的 3,000 个独立逻辑坐标（9,000 张物理表）；每个坐标启动现有 Host 和其实际发布目录，不是 9,000 表构建于单个巨型 Graph 的性能测试。实际查询 statement 记录于**业务数据库**，不把 ledger 或 schema 准备 SQL 算作实际业务查询。每组因果链期望由独立夹具算式事先确定。默认回归使用小规模，规模组与其他独立负对照不累加。本体继续保留原有资料片。

最终独立重跑（不是与前一轮叠加）：9,000 张物理表、126,000 行，十二组各 3,000 个实际受理请求，全部符合独立期望；四个正常查询组与两个金额不符组共执行 18,000 条业务 SELECT，六个明确停止组总计执行 0 条业务 SQL。规模测试整体 207.012 秒，包含数据库准备、实例/发布、请求日志、查询与断言；不等于单次查询延迟。相同初始金额只改变月份的控制组查到 98 而不是 159，并返回 TOTAL_MISMATCH。额外独立小样本核对裸 JOIN 477 对两个登记 EXISTS 159，验证直接调用、独立字段禁止、篡改 SQL 参数、正式检查前后撤权、同 qid 改写/重放、不同 catalog 拒绝等。默认回归 205/205。详见 [本轮观测](../benchmarks/reference_frames/20261227/expense_readonly_recorded.json)。

边界：真正 OCR、语义模型、真实企业权限、分布式快照/事务、局部知识修订发布与独立反馈证据尚未接入；这三幕完成的是只读合成业务链。黑话不明的当前请求保留 PAUSED，并不声称已经能在同一 qid 追加材料后继续执行。第四、五幕（修订续接、实际交付双轴回执及远端写操作恢复）暂不实现。没有新增第二套本体，也没有用业务硬编码替代系统已有的知识及执行验证。
