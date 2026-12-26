# 求职级复审：知识发布的持久化与并发边界

**仓库复现入口：** 在仓库根目录运行 `python benchmarks/reference_frames/20261224/run.py publication`。下文保留原隔离实验说明；运行器复制所需代码至新临时目录，不覆盖记录结果。

2026-12-24；公共仓库基线 guide-driven-tool-framework commit 5293cab880bd66575bea6932e74ffc761cb4422f。当前迭代为隔离、可复现实验，未改公开仓库。所有数据由脚本合成。

## 复审结论
设计可行性：对于已登记的完整结构化事实、作用域、优先级和输出合同，可以实现可复现的版本化派生视图、动态反向索引和局部重建。这不证明经验主义人工智能总体可行、知识自动抽象、真实业务上线、权限安全或任意规则语言均可构建最小影响集。上一轮 50 次发布共用 54,000 个原文，不是 270 万独立样本；1.61 ms 是不同内存局部操作的中位数，不能当服务端到端响应。148 项原仓库回归与各次独立实验分开。

## 本次迭代
复用前一轮隔离引擎并调用公开仓库真实 Graph/BitmapGraph。将原始事实存入 SQLite 文件，固定源坐标摘要。发布在 WAL + synchronous=FULL 的单节点 SQLite 写事务内一次登记：内容寻址回执块、发布元数据、每域块引用、幂等回执和当前主线指针。读者固定版本；发布前检查期望父版本。规则与回执持久化，冷读时根据回执块重建反向索引，不复用旧进程的缓存。每个候选在事务前按规则全量独立核验，实际提交重查父版本与操作号。

## 测试
- 真实子进程 os._exit(77) 三处注入：写块后、写发布引用后、更新 head 后但未 commit；重新打开数据库，完整核对原版本，未保留孤儿块或回执。
- commit 后、返回前杀死子进程；原请求重发获得同一版本，改 payload 重用请求号拒绝。
- 5 轮双独立写进程同步准备，实际 SQLite WAL 文件并发提交，同一父版本每轮一成功一 STALE，无静默覆盖。
- 真实 WAL 读事务跨越写入提交，保持旧版本；新事务见新 head。
- 全局规则及撤销，走全量路径；复原前一发布的回执、规则反向索引与域汇总。
- 10 个持久版本逐一复算 54,000 回执和 300 汇总、范围反向位图；数据库 integrity_check 及 foreign_key_check 通过。原文摘要保持；SQL UPDATE 测试被触发器拒绝（非认证、权限或抗恶意数据库管理员测试）。

结果文件 durable_results.json。每轮独立事件计数，不将同一批 54,000 条累计成独立样本。5 场竞争成功写事务耗时中位数约 35.89 ms，准备耗时包含冷读、图构建、完整语义核验、等待同步屏障，不是纯查询或单独发布耗时。全历史恢复并完整复验约 4.85 秒；包含全部计算和完整性检查，不能当作启动耗时。checkpoint 后 SQLite 文件 6,172,672 bytes，10 个版本登记 3,000 条块引用、308 个唯一内容块；样本布局及重复内容影响压缩，不是通用比例。

## 面试官仍应质疑什么
1. 业务规则完整性和权威来源：固定规则基线不能验证自动抽象或处理不确定的业务规则。规则冲突/权限合并审查不由该 SQLite 试验替代。
2. 原文拓展：实验固定 54,000 条来源；新坐标、原文追加、图边关系修改、跨版本坐标迁移需另外验证。
3. 真正生产部署：多节点、掉电、复制一致性、跨服务权限/认证、回执来源与故障报警、持久化层恶意篡改未测。数据库单文件事务不等于分布式共识。
4. 公开可复现性：当前公开仓库仍是既有基线；本包需经用户决定后再纳入公开仓库。不应假称所有隔离实验已在 Git 上。企业报告只作为独立业务证据，不放在公开资料。
5. 吞吐成本：内存算法、冷启动/审查、事务提交与读者响应必须分开，不能使用此前 1 ms 指标充当真实业务 SLA。

## Interview-ready wording (evidence, not a deployment claim)
"Designed and validated a versioned, reference-frame-aware knowledge access prototype. On a fixed synthetic dataset of 54,000 source records, the isolated implementation preserved historical views and incrementally rebuilt derived indexes. A separate SQLite publication harness survived process exits at three pre-commit points, recovered a committed-but-unacknowledged request idempotently, and rejected stale competing writers in five real dual-process rounds. These results validate the tested mechanisms, not production readiness."

## 复现
Python 3.12.16，SQLite 3.55.0，标准库。随附上游三个源文件未经修改；engine.py 从上一轮隔离试验拆出，可从实际数据库记录加载源坐标。运行：
```bash
PYTHONHASHSEED=0 python durable.py
```
脚本生成新的测试目录与 SQLite 文件；不改变其他文件。原仓库 148 项回归另行通过。

Original recorded output / 原始观测：[durable_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/publication/durable_results.json)。
