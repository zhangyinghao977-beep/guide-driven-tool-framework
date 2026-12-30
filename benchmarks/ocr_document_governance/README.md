# 资料片：OCR 文档分流与四阶段证据治理

**English summary:** Two independent, synthetic, reproducible business experiments. The first compares exact registered document routing, lexical TF-IDF and actual MiniLM retrieval under the same scope and verification boundary. The second runs a four-stage invoice workflow through the existing Graph/MainGuide, separates raw evidence, mapping, current booking and historical scoring, and exposes both detectable mistakes and a deliberately unobservable shared-source error. No actual OCR, customer records, production writes, external receipts or new core framework.

本资料片与 [已有知识治理与局部重建资料片](../governed_invoice/README.zh.md) 共用既有框架；这里只登记新的业务验证，不复制基础设施。两个实验的生成器相互独立，不把不同实验的样本数累加成一个准确率。

## A. 文档候选分流：12,000份合成文本

240个独立范围、2,880条注册路由、12,000行唯一合成文档文本（实际 SQLite 记录）。24个语义类别、96个未登记措辞片段；文档独立生成，但措辞家族会复用。4,200份未登记措辞与已登记精确标记零重合。

所有方法使用相同范围与结构校验：精确标记边界、同一行的必要锚点、必要字段、明确冲突和未知范围。精确出现两个路由必须澄清，不能让向量排序覆盖已知歧义。对未登记表达，向量提供候选；只有独立的模拟权威证据确认一致时才允许分流。无证据时不自动确认。

| 策略（各用同一12,000份数据） | 已登记正确 /2,800 | 未登记、有模拟独立证据正确 /2,800 | 无证据候选Top1正确 /1,400（不确认） | 已知异常正确处置 /4,200 |
|---|---:|---:|---:|---:|
| 精确符号 | 2,800 | 0 | 0 | 4,200 |
| TF-IDF | 2,800 | 1,182 | 576 | 4,200 |
| 符号+TF-IDF | 2,800 | 1,182 | 576 | 4,200 |
| 范围内 MiniLM | 2,737 | 2,325 | 1,168 | 4,200 |
| 符号+MiniLM | 2,800 | 2,325 | 1,168 | 4,200 |

所有策略在1,400个无证据请求都不自动分流。MiniLM未登记、有证据组Top3包含2,722/2,800个真实候选；475个错误Top1被独立证据拒绝，而不是被确认为业务事实。Top3命中不等于分流成功。TF-IDF是词汇稀疏向量，不是神经网络或完整RAG。

另有800个故意构造的内部自洽、实际语义错误标记：符号及混合方法会忠实接受错误的已登记标记，800/800错误；纯范围内MiniLM错确认787/800。后来给相同800例提供独立的模拟权威证据，800/800都标记复查（不是新增独立样本，也不自动改写全局规则）。该边界不可从相关度自行解决。

本次单轮实际决策时间：精确符号0.344s，词汇向量4.169s，混合词汇2.397s，MiniLM16.276s，混合MiniLM9.539s。混合MiniLM实际排序调用7,800降至4,200，整体决策时间下降41.4%，但保留语义请求的p95相近。本次模型权重+tokenizer为23.684MB，决策阶段峰值进程RSS 49.90MB（符号）/139.16MB（MiniLM）/138.82MB（混合MiniLM）；记录文件包含索引payload、模型、时间等分项。未计人类知识登记成本、真实OCR、LLM生成或生产响应时间。

局部重建：修改一个范围中一条已登记路由文本，仅重建该范围（12路由）与全量240范围（2,880路由）比较；全部索引项一致、重核该范围58份文档、其余239范围不变。本轮实际MiniLM混合局部15.223ms/全量3558.460ms；独立范围词汇IDF与固定模型是成立条件，不代表任意全局图变更、模型更新、发布流程均能局部重建。

原始汇总和可核对边界：[document_recorded.json](document_recorded.json)。

## B. 四阶段入账证据：3,600份合成文档

实际现有 Graph/MainGuide，4个包含的SubGuide、5个节点Tool、3,600个登记规则叶子（图3610节点/3609条边）。120个公司范围、3种保留文本布局、16种独立条件×225份；真实只读SQLite 2,160条规则行用于读取/税额计算，外部回执完全模拟。

| 阶段 | 独立职责 |
|---|---|
| 原始读取 | 模拟初次读取的值、行号/字符跨度；对保留文本用独立实现重读，缺字段及歧义暂停；校验请求源标识和摘要 |
| 分类/映射 | 类别分类独立于位置检查；按注册角色、动作、范围、适用状态和版本核对映射 |
| 当前计算/回执 | 动作本身决定位置是否必要；只读SQL计算再独立重算；回执绑定请求、来源、范围、版本与载荷 |
| 历史评分 | 只评估旧口径；明确版本/范围/角色的合法历史评分例外不能回写当前确认结果 |

对照为**特意构造的耦合负对照**，不是既有企业实现。两路相同3,600份数据，不是7,200份独立样本：

| 独立指标 | 耦合反例 | Guard |
|---|---:|---:|
| 模拟当前确认 | 2,925 | 1,125 |
| 评分前错误当前入账 | 1,800 | 225 |
| 评分后暴露的错误当前入账 | 1,575 | 225 |
| 无效回执确认 | 675 | 0 |
| 历史评分反向改写模拟当前结果 | 1,125 | 0 |
| 无独立证据的共同源/语义错误 | 225 | 225 |

上述不同指标可能重叠。不能把评分后的正确呈现或一致性当成评分前的正确当前确认，也不能以“确认总数更多”衡量有意阻断异常的业务流程。Guard确实保留225份不可辨识的共同源错误，**不是零静默业务错误**。

第一阻断节点（或预期无阻断）3,600/3,600与独立合成真值预期一致，阻断分支后续节点未运行。原始读取900、分类映射675、当前计算675、回执225、历史评分225；其他900没有阻断，包含共同源错误。历史评分异常复核的225个案件仍保留正确当前确认。

几个具体控制：
- 读数11505+66755=78260被同步错读为11838+66755=78593，头部总额也变化；两组加法都自洽，但原文重读在原始层发现差异。
- 角色/动作错、映射歧义、条件不适用各225份：耦合反例在评分前已错确认，评分反向改写最终呈现后碰巧恢复正确代码各225份；这不能视为原始入账正确。
- 位置必要/可选各225份：Guard均完成分类映射；仅必要位置缺失的225份在当前计算前暂停，位置可选225份正确确认。
- 合法历史评分例外225份评分接受、当前确认不变；范围错误例外225份仅评分复核、当前确认不变。
- 旧请求回执225份被阻断，不进入评分。隐藏业务类别错误225份在两个观察的源文本都自洽、且无独立证据时仍错误确认。

保留字段行号和字符跨度是来源绑定的一部分，本轮**没有单独覆盖相同字面值被取自错误的买方/开票方角色位置**，也没有单独扰动源文本字面SOURCE/TENANT字段与可信请求身份之间的一致性。不能宣称对所有同值来源错位完成证明。独立重读是保留的合成文本的第二种解析实现，不是真实图像OCR或物理独立传感器。

原始汇总、16组计数、开销与来源边界：[ocr_recorded.json](ocr_recorded.json)。

## 复现

仓库根目录下运行；核心 Tool 无新增第三方依赖。B需要Python 3.13.9标准库、现有 prototype/knowledge_graph.py 与 framework.py 及其现有模块。使用默认仓库根，无需另外的项目或外部模型：

~~~sh
python benchmarks/ocr_document_governance/ocr_guard.py --out ../benchmark-output/ocr-stage
~~~

默认只保存 compact recorded.json。可选 --save-raw 生成约20MB合成逐条记录以及目录/样本，建议存放于库外，**不要提交生成数据**。公开复现计算规范UTF-8/LF摘要；存档原始Windows换行摘要保留于记录中，用途不同。

A可选择单臂运行。基准程序测量RSS需要psutil；TF-IDF可选依赖numpy/scikit-learn，Dense可选numpy/tokenizers/onnxruntime。本次版本：numpy2.1.3、scikit-learn1.6.1、tokenizers0.23.3、onnxruntime1.32.0、psutil5.9.0。实验依赖不进入核心。建议使用独立虚拟环境，设置OMP_NUM_THREADS=2、OPENBLAS_NUM_THREADS=1、TOKENIZERS_PARALLELISM=false。

~~~sh
python -c "from pathlib import Path; Path('../benchmark-output/ocr-doc').mkdir(parents=True,exist_ok=True)"
python benchmarks/ocr_document_governance/document_scale_v2.py --strategy symbol --out ../benchmark-output/ocr-doc/v2_symbol.json
python benchmarks/ocr_document_governance/document_scale_v2.py --strategy tfidf --out ../benchmark-output/ocr-doc/v2_tfidf.json
python benchmarks/ocr_document_governance/document_scale_v2.py --strategy hybrid_tfidf --out ../benchmark-output/ocr-doc/v2_hybrid_tfidf.json
python benchmarks/ocr_document_governance/document_scale_v2.py --strategy dense --model ../model --out ../benchmark-output/ocr-doc/v2_dense.json
python benchmarks/ocr_document_governance/document_scale_v2.py --strategy hybrid_dense --model ../model --out ../benchmark-output/ocr-doc/v2_hybrid_dense.json
python benchmarks/ocr_document_governance/postcheck.py --result-dir ../benchmark-output/ocr-doc --require-all
~~~

只运行符号或部分策略时，最后一条去掉 --require-all。每个策略以独立进程记录RSS。模型文件不随仓库提供：

- [固定 MiniLM ONNX 权重](https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/cb3d680149bf9a3209564e1b27ab3bb355b65707/onnx/model_quantized.onnx) → model/model.onnx；SHA256 afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1。
- [固定 tokenizer](https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/cb3d680149bf9a3209564e1b27ab3bb355b65707/tokenizer.json) → model/tokenizer.json；SHA256 da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0。

本资料片合入前复验B全部3,600个样本及A符号臂全部12,000个样本，所有分组计数逐项与存档一致；A的800个同样本外部证据反证和锚点/边界后检一致。神经与词汇对照保留原先真实执行记录，不重复累计次数。仅提交代码、小型汇总和说明，不提交大批合成文字、运行日志或模型权重。
