# OCR + 数据查询 Tool 的业务 Guide 编排闭环

**仓库复现入口：** 在仓库根目录运行 `python benchmarks/reference_frames/20261224/run.py ocr_query`。下文保留原隔离实验说明；运行器复制所需代码至新临时目录，不覆盖记录结果。

2026-12-24。上游公开仓库 guide-driven-tool-framework commit 5293cab880bd66575bea6932e74ffc761cb4422f，真实复用 Graph.build_guide 与 MainGuide。实际 Tesseract 5.5.0 OCR 及真实 SQLite 参数查询；发票 OCR / 过账核对 / 金额比对的三个小能力适配器为本实验新开发，并在两份 Guide 中原样复用。不是已有生产系统代码或真实 MCP 网络。

## 业务流程
虚构图像 → OCR 提取发票号、供应商、金额（独立回执） → 按测试身份授权及固定字段条件发起只读数据查询 → 唯一记录进入金额互证 → 成功或人工复核。来源单据与查询回执分别绑定 questionID 和知识版本。角色权限与 SQL 模板由数据查询 Tool 执行，不允许 Guide 直接操纵。OCR 不识别必要字段、无已授权过账记录、重复记录、金额冲突、故障、回执不一致等均不自动通过。

两种业务 Guide 仅更改 JSON 中高金额匹配的后继：普通版正常匹配，特殊版高金额转人工复核；三个 Tool 的代码与合同完全不变。新增流程由已注册工具构成，分支只能提供 Guide，不可修改工具合同。MainGuide 的原有结构验证之外，本实验增加发布时控制流检查（正向终止前有完整独立回执和成功验证，无被吞掉的失败；拒绝必须终止）。验证七个恶意/错误编排，包括把金额冲突改成通过、拒绝改通过、漏查数据库、漏分支、修改 Tool 合同、后续失败被掩盖、未登记终止含义。均拒绝。本实验仅覆盖所注册的简单无环只读流程；不证明任意 workflow 全部安全。

## 口径
每种 Guide 独立运行同一 200 张由 Pillow 生成的清晰英文结构化发票图（十类各 20），真实 OCR 对其中完整的 180 张逐字段对照；20 张故意缺金额。实际 SQLite 9,410 行（9,000 无关记录，同发票异供应商干扰项，部分未过账 draft、异区域等）。200 个预期结果逐项验证；权限拒绝零 SQL。回执错绑、查询故障是显式故障注入，不是真实服务超时；拒绝角色为测试身份，不是生产认证。标准版 40 张正常匹配，高额复核版 20 张匹配并将另 20 张转复核。各自 200/200 预期分支正确，180/180 完整 OCR 正确，不能合并为 400 张独立发票或推广至真实扫描。先验证全部再抽样。数据库行数未变，读查询以 mode=ro 连接。未验证实际过账回写、跨服务网络、正式身份/撤权或企业数据。

## 复现
Python 3.12，Pillow，系统 Tesseract 5.5.0 及 eng 语言数据，DejaVu Sans Mono 字体。随附原仓库三个源码文件未修改。
```bash
PYTHONHASHSEED=0 python workflow.py
```
standard_guide.json / high_review_guide.json 是两个业务编排配置；workflow_results.json 是最终单轮详细回执、统计、计时。原仓库 148 项回归另行通过；原始实验运行时未推送公开仓库。

## 发布门禁配置边界 / Publication gate boundary

现有 `validate_publication()` 是发票场景的发布校验示例，不是已实现的任意业务通用解释器。后续可把输入回执、成功条件、必须终止分支等声明为由独立维护者登记的策略；普通业务 Guide 编辑者不能修改可信 Tool 合同或发布校验策略。新增 Tool 的实际实现仍需开发和注册。

The current validator is intentionally specific to the invoice example. A configurable, independently governed publication-policy layer is a proposed extension, not a feature claimed by this prototype. A Guide author must not be able to rewrite the trusted validation policy or Tool contracts.

Original recorded output / 原始观测：[workflow_results.json](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/blob/be9620c3ec872bcd375478e8010019084d3a141b/benchmarks/reference_frames/20261224/ocr_query/workflow_results.json)。
