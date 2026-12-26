# 同口径：共享热索引、SQL 按需、编码优化

**仓库复现入口：** 在仓库根目录运行 `python benchmarks/reference_frames/20261224/run.py hot_access`。下文保留原隔离实验说明；运行器复制所需代码至新临时目录，不覆盖记录结果。

2026-12-24，guide-driven-tool-framework 基线 commit 5293cab880bd66575bea6932e74ffc761cb4422f。四种路径调用真实 SQLite 或上游 Graph/BitmapGraph；额外两种紧凑编码是本次隔离优化。全部合成，无模型、无生产系统、未推送 Git。

## 统一口径
54,000 条知识原文与已登记回执（300 个域），同一物理 SQLite 库含整数主键以及域、类型、位置复合索引。冻结 32 条请求，24 条局部（15/60/180 行）和 8 条大范围（5,400/18,000/54,000 行）。每条路径返回完整相同的 9 列有序记录，包括原文、规则及修订、动作；逐条与独立列表扫描的数量及 SHA-256 校验。实际计时包括完整行取回和 JSON 序列化/摘要，不是只统计候选。操作系统文件页先读取一遍，不是磁盘物理冷启动。

- repeat：8 个线程各请求重新读取 54,000 条、创建 Graph/BitmapGraph，然后定位并返回，故为故意低效的重复应用加载基线，不是正常生产 RAG 或 SQL 服务。
- hot：一次加载原文、回执、Graph/BitmapGraph，后续共享只读索引和材料。
- sql：每请求 SQLite 参数化按需 SELECT，独立只读连接。
- hybrid：一次加载 Graph/BitmapGraph 范围索引（不加载原文），定位整数 ID 后用 SQLite 参数化 IN 分批返回。
- coded_hot / coded_hybrid：额外独立对照，把文本图对象代表的 ID/范围映射成整数位位置与位图，前者共享内容数组，后者只保留位图、按整数主键访问 SQLite。固定坐标前提无新对象追加，非现有仓库原生实现。

每种路径在独立进程执行同一 32 请求，各一次，8 个 Python 线程并发；记录首次索引加载（若有）、并发整批墙钟、分规模请求耗时及进程常驻/峰值 RSS（含 Python/图构建/SQLite/结果序列化）。文件页缓存相近；不累计重复或其他历史实验次数。这不是吞吐压测的多轮统计。并发结果深受 Python sqlite3 逐行材料化/GIL/线程争用影响，不可把此倍数当作数据库原生能力，以此另加 1 线程诊断（排除 repeat，单独执行其余五种）。1 线程局部 SQL 中位数 0.34 ms，证明不能把 8 线程争用归因于 SQL 本身。

## 复现
Python 3.12.16，SQLite，标准库。随附三个上游源码未修改。先运行 benchmark.py（生成新 SQLite 文件，repeat 可能耗时四分钟以上），然后：
```bash
PYTHONHASHSEED=0 python benchmark.py
PYTHONHASHSEED=0 python coded_driver.py
BENCH_WORKERS=1 PYTHONHASHSEED=0 python serial_driver.py
```
warm_results.json 四路主结果；optimized_results.json 两路编码额外对照；serial_results.json 单线程诊断，各自 32/32。queries.json 记录请求条件。未测写并发、实际物理 IO、缓存失效和运行时跨版本更换。查询本身使用冻结已登记的原文及回执，没有测自然语义生成或权限。

Original recorded output / 原始观测：[optimized_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/optimized_results.json)。

Original recorded output / 原始观测：[serial_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/serial_results.json)。

Original recorded output / 原始观测：[warm_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/hot_access/warm_results.json)。
