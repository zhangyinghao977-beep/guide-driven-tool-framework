# 独立复现 / 范围

仅含我方历史对照脚本与合成运行记录；本目录是证据层，不包含疏影的源 ZIP、第三方依赖、模型或真实业务资料。对照源为公开审查提交 67d90904374aef1d4d41ead0d892f4df0bb5d062。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install langgraph==1.3.6 langgraph-checkpoint==4.4.2 wrenai==0.19.0 wren-core-py==0.9.0 duckdb==2.0.1 sqlglot==29.0.1
export LANGSMITH_TRACING=false
export GUIDE_REPO="$(cd ../../.. && pwd)" # from benchmarks/flagship/comparison
python compare_workflow.py native --domains 3000
python compare_workflow.py langgraph --domains 3000
python compare_workflow.py langgraph_cached --domains 3000
python compare_workflow.py resume --domains 3000
python compare_query.py native --domains 3000
python compare_query.py wren --domains 3000
python compare_query.py controls
# 如已拥有并解压疏影提供的 v2 原包：
python review_v2.py /path/to/expense_recon_expansion_v2_20261227 --cases 3000
```

Windows 可使用相应终端启用 .venv 并设置环境变量；RSS 使用 Linux 的 resource.ru_maxrss 口径，Windows 原生 Python 可能不支持。程序在本地虚构 SQLite/DuckDB 运行，不访问企业数据、模型、账户或生产服务。各对照应分别运行，不并发；环境/机器/版本变化时耗时不同，不覆盖记录。
