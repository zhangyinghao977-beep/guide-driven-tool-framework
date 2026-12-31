# 数据查询：参考系与原文守卫（资料片）

独立合成研究资料片。依赖本仓库已有 `prototype/sql_scope.py` 与 `prototype/knowledge_graph.py`，不更改本体；所有数据库、业务字段、租户、关系卡、原始请求均由固定种子合成生成。不含生产数据、公司文档、真实客户、模型权重或第三方实验包。受独立审查提出的反例启发，重新设计公开可复现的控制试验。目标是检验检索、已登记关系、权限、原文与执行的边界，而不是宣称某种方案普遍更优。

**English summary.** This synthetic research expansion studies reference-frame filtering, explicit relationship validation, stable index maintenance and raw-request slot checks. It preserves executable source and small recorded summaries; raw generated data can be regenerated. It is not production evidence, a general natural-language benchmark, a full RAG pipeline or a guarantee of truthful knowledge. Unknown and conflicting cases require review; vector similarity only proposes candidates. Existing Tool core is reused, unchanged.

**2026-12-31 follow-up / 执行补充：** [Nested SQL, delivery limits, cache scope and fresh-read template reuse](execution_followup/README.md). Four independent standard-library experiments; core unchanged.

## 最短入口

从仓库根目录，安装研究所需可选依赖到独立 Python 环境（本体零第三方依赖不变）：

- Python 3.13.9；numpy 2.1.3, scipy 1.15.3, scikit-learn 1.6.1, psutil 5.9.0。
- 神经向量实验另需 onnxruntime 1.32.0、tokenizers 0.23.3；不要求模型即可运行以下检查。版本为实测环境。
- 命令中的路径基于本资料片位于 `benchmarks/query_reference_frame/`。仓库根目录自动寻找 prototype；独立拷贝时可设置 TOOL_PROTOTYPE 为现有 prototype 目录，Graph 入口显式传 --tool-repo 仓库根。

```sh
python benchmarks/query_reference_frame/smoke.py --tool-repo .
python -m unittest discover -s benchmarks/query_reference_frame/sql -p "test_*.py"
```

无模型实际 SQL 路径（输出到仓库外，自己先建立 output 目录）：

```sh
python benchmarks/query_reference_frame/sql/sql_benchmark.py --domains 30 --output ../output/sql_smoke.json
python benchmarks/query_reference_frame/slot_guard_followup/slot_guard.py --skip-model --output ../output/slot_guard_no_model.json
```

前者是90物理表的小型入口 smoke，不计入已记录9000表证据；后者实际重跑两组3000请求的确定性守卫与独立负对照，不包含模型阶段。所有 benchmark 显式要求 output/out，防止直接覆盖记录或意外生成大文件。smoke 验证 Graph、维度 exact predicate 和位图 oracle，而非重跑深度模型大规模研究。

## 记录索引与主要发现（每行独立分母）

| 记录 | 已执行规模及边界 | 实际发现 |
|---|---|---|
| [数据查询规模](sql/recorded_final.json) | 9000 SQLite 物理表、54000字段、6000物理 FK、351381数据行，3000请求/arm；600未登记生成措辞（32语义表达词干×30句式，四种基本指标） | 共同门禁下每 arm 1200条已确认 SQL 正确、1200正确拒绝/歧义、600待澄清，0静默执行错误。刻意绕过 fanout 校验实际坏 SQL 400/400错值。未知措辞 TF-IDF top1=311/600，MiniLM top1=287/600、top3=532/600；只有候选价值，不能直接信任。60局部修订域（120字段文档）符号/全量一致、实际 SQL 60/60；量化 MiniLM 完整候选序仅39/60相同。 |
| 01a [索引稳定性](stability_followup/recorded.json) | 900个数据域、2700物理表、16200字段、105103行；3600个不同候选字段文本 | 同一冻结索引+query vector 五次每次900/900数值及排序相同；同 batch 重新编码900/900相同。换等长 batch peer 900/900漂移；只增8个 PAD 285/900漂移。360行局部更新保留所有3240未变向量；全量重编码使3224未变行漂移，full/local top1仅711/900一致。固定批次与记录版本是条件，不归因于未经隔离证明的单一量化机制。 |
| 01b [字段关系](relation_followup/recorded.json) | 1200合成业务范围，六字段/七关系卡每域；960确认、120明确否认、120未知 | 名称/描述不能确定未提供关系。真实 Graph 给出960确认、120否认、120未知。两个关系反转世界在字段语义不变时排名不变；[字面反例](relation_followup/literal_case.json)、[提示词对照](relation_followup/positive_prompt_controls.json)是同一测试集/独立小探针，不是新增1200数据。 |
| 02 [关系维度](relation_dimensions/recorded.json) | 720独立生成合成上下文（24类×30），七种双向最小对照 | 双向排序都正确/720：方向36、类型699、确认/否认688、确认/未知315、否认/未知681、范围421、条件548。实际精确谓词单独验；相似度不是事实/置信概率，方向/否认/未知区别属于明确登记边界。 |
| 03 [参考系约束](relation_reference_frame/recorded.json) | 900合成范围、13545卡；同一 actor 授权池11685卡，90额外历史切换检验 | 精确索引与独立扫描匹配900/900；720明确请求平均授权候选13.229降至1.375。180同框多候选，MiniLM 同授权池 top1 73/180、参考系内105/180；全仍仅建议，不自主执行。已缓存检索/核验23.125ms→13.785ms，共同查询编码1355.435ms不变；本研究并未实际跳过模型。 |
| 04 [原文槽位与条件调用](slot_guard_followup/recorded.json) | 1000域、3000物理表、18000字段、2000 FK、117259行、12000独立注册关系边。两组各3000请求、每个被损坏请求仅改一槽 | 固定150/450受损样本；blind 共用权限版本检查，仍100/300静默错槽；模拟70%低置信标记残留30/92。独立原文核验150/450全部停止、干净2850/2550实际SQL正确；分母与随机注入不同。缺失/多义各300负对照正确澄清，独立共享错误KB控制200/200都错语义（198错金额），不能凭一致性保证正确。实际 MiniLM 另有3000请求、1500唯一/600拒绝/900多候选；条件调用3000→900，输出3000/3000相同，真实SQL1500/1500、候选顺序900/900相同，实测已加载服务17.7686s→5.4583s（约3.26倍）。 |

## 共同限制与设计分工

- 符号和向量不是两个必须分裂的系统：共同保存已知语义、索引、权限与原文。确定唯一登记事实不必额外问神经模型；若没有确定的登记关系或有多个候选，则进行受限探索、澄清、复核。未知 ≠ 否认，向量高分 ≠ 已确认关系。
- 已登记事实只能在给定参考系/条件/权限/版本内确认。独立原文验证检测的是**明确、可解析、可登记**的需求与中间拟稿偏差，不是任意自然语言翻译保证。共享错误、尚未观察的外部变化可能使所有内部检查共同失去依据。需要独立反馈和事实登记的治理流程，不能诉诸本地一致性来捏造答案。
- 真实 SQLite 执行使用已有 Reader 封闭文法和独立 Python 行级 oracle；不声称任意 SQL 或跨数据库分布式事务验证。仅确认关系卡的实验没有 SQL 执行。条件短路仅和刻意无条件调用的相同管道相比，未测在线生产、完整生成 LLM、远端网络、生产并发及业务知识真值成本。
- 同一冻结索引和固定 query vector 可稳定重复访问；同一文本在不同 batch peer/padding 可能获不同向量。要定义原值保存和等价全量重编码是不同目标，固定版本与批次协议，再对业务排序等价性测试。不要把向量数值变化直接当业务知识变化。
- 所有已记录分母独立（其中提示词、历史切换、字面反例为同一数据的附加对照）。生成样本不是独立真实企业案例；模型结果依赖具体语料、措辞、候选域、池化和数值实现。不得将单次时间比当通用加速或直接比较前后不同任务。

## 完整实测的复现

固定实际 MiniLM：Xenova/all-MiniLM-L6-v2 revision `cb3d680149bf9a3209564e1b27ab3bb355b65707`。按链接自行保存到模型目录，**不在仓库中分发模型二进制**：

- [onnx/model_quantized.onnx](https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/cb3d680149bf9a3209564e1b27ab3bb355b65707/onnx/model_quantized.onnx) → model.onnx，SHA256 `afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1`。
- [tokenizer.json](https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/cb3d680149bf9a3209564e1b27ab3bb355b65707/tokenizer.json) → tokenizer.json，SHA256 `da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0`。

```sh
python benchmarks/query_reference_frame/smoke.py --tool-repo . --model ../model
python benchmarks/query_reference_frame/sql/sql_benchmark.py --domains 3000 --model ../model --output ../output/sql.json
python benchmarks/query_reference_frame/stability_followup/index_stability.py --domains 900 --model ../model --output ../output/stability.json
python benchmarks/query_reference_frame/relation_followup/relation_probe.py --model ../model --tool-repo . --out ../output/relations.json
python benchmarks/query_reference_frame/relation_followup/literal_case.py --model ../model --tool-repo . --out ../output/literal.json
python benchmarks/query_reference_frame/relation_followup/positive_prompt_controls.py --model ../model --tool-repo . --out ../output/prompt_controls.json
python benchmarks/query_reference_frame/relation_dimensions/dimensions.py --model ../model --out ../output/dimensions
python benchmarks/query_reference_frame/relation_reference_frame/reference_frame.py --model ../model --out ../output/frames
python benchmarks/query_reference_frame/slot_guard_followup/slot_guard.py --model ../model --output ../output/guard.json
```

先创建所需外部目录；Linux shell 可设置 OMP_NUM_THREADS=2、OPENBLAS_NUM_THREADS=1、TOKENIZERS_PARALLELISM=false，PowerShell 对应 `$env:OMP_NUM_THREADS="2"` 等。维度和参考系生成各自 dataset/raw JSONL（在指定输出目录），历史结果里的 `files` 保留原始生成文件 SHA256 供复核，仓库仅存小型汇总。数值与时间可能因机器、浮点运算、推理批次不同变化。SQL、stability 和 guard 共享 `sql/mini_encoder.py`；关系/维度/参考系保持各自原先截断、padding和组批语义，避免重构导致实测数据漂移。已记录原始研究使用基线 `88f4ec13159c3eb484507471821d733fa6c3b0b2` 的 Tool 核心；当前公开目录仅对路径、显式输出及无模型复核入口做适配，保留完整原始小型记录。详见 [源与记录哈希](SOURCE_TRACE.json)。

## 整理后验证

本目录独立运行：Graph 1200/1200登记关系+2分开的字面控制；720上下文×7维度精确控制；900参考系位图+90分开的历史检查；模型哈希与相同 batch 两行384维重编码检查均通过。SQL 单测7/7；30域 SQL smoke（90物理表）与1000域 slot guard no-model 两入口均退出0，两组受损计数与原记录一致。此处没有重新运行三套完整神经向量大规模试验；原始小型结果原样保留并可完整复现。
