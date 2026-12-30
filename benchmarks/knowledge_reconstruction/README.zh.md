# 第四资料片独立复现：树与图、补丁与原文

[设计说明](../../docs/EXPANSION_04_BIDIRECTIONAL_KNOWLEDGE.zh.md) · [资料片3](../governed_invoice/README.zh.md)

```sh
python -B benchmarks/knowledge_reconstruction/reconstruct.py --domains 3000 --out reconstruction-rerun.json
python -B benchmarks/knowledge_reconstruction/bridge.py --out bridge-rerun.json
```

Python 3.10+ 标准库，Windows 可加 `-X utf8`。不需要联网或模型。每个主要实验独立 3000 域/例。记录文件仅包含合成数据的汇总与一个抽样，重跑须使用新文件名。计时因环境而异。

- `reconstruct.py` 使用既有 Graph 注册树父子、用途、对象引用和语义交叉关联；SQLite 保存实际原始字节。图到旧树和新参考系的重建分开判断；只要层级、原文校验或引用缺失就拒绝猜测。
- `bridge.py` 引用资料片3实际业务规则及现有 Guide。纯位置变动不改规则内容或权限；经过模拟独立审查的语义修订使用原依赖闭包局部执行。
- 可逆补丁示例从末态和完整逆向序列还原原始字节（原文仅保留作独立核验）；丢失旧内容或信息不足时拒绝。不是凭补丁数量猜测历史。
- 非树关系保留在图中，并未宣称裸树足以恢复全 graph。图本身仍完整构建；单次树移动的影响范围是路径上的逻辑变化，不是实测全量索引局部写入性能。
- [recorded.json](recorded.json) 与 [bridge_recorded.json](bridge_recorded.json) 为本轮结果。不得与资料片3或历史复跑次数相加。未修改现有 `prototype/`，未接入真实个体记忆和生产业务资料，未公开发布。
