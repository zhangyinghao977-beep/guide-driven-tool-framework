import json,statistics as st
from pathlib import Path
r=json.load(open('results.json')); sw=json.load(open('construction_sweep.json')); pc=json.load(open('permission_control.json'))
modes=['fresh','components','fragment','template']; names=['重构','独立片段','逻辑骨架','物理SQL模板']
phases=['cold','hot','sparse_update','broad_update']; labels=['冷启动（全部新组合）','热复用（变化参数及身份）','1%领域更新','30%领域更新']
def med(rs,p,k): return st.median(x[p][k] for x in rs)
e=r['evaluations'][-1]; b=e['modes']
lines=['# SQL复用与失效边界：独立合成实验（2026-12-25）','','## 实验范围',
'以公开仓库 guide-driven-tool-framework 的 bab611442bc3893df6cae5e0a0ea93530fc86c93 为设计参照；本代码为独立的结构化SQL构造部件实验，并未替换仓库现有实现。无公司数据、真实MCP调用、LLM或RAG。','',
'使用相同已确认工单、数据、权限门禁及独立Python结果判定。四条路径分别为每次构造完整逻辑及物理SQL、复用独立SELECT/FROM/WHERE/GROUP BY组件再组装、复用可绑定物理表名的完整逻辑骨架、复用含物理表名且参数化的完整SQL。所有路径按当前授权传入参数并执行查询；不缓存业务结果。模板按领域、逻辑用途、规则版本和结构条件分区；门禁拒绝过期工单和无授权请求。受信编译产物签名验证不是任意SQL AST检查或防篡改证明。','',
f"Python {r['python']}，SQLite {r['sqlite']}；SQLite的Python连接缓存语句数设为0，单进程内存数据库。实际建表规模："+
'、'.join(str(x['physical_tables'])+'表/'+str(x['rows'])+'行' for x in r['evaluations'])+'。每领域3表（invoice/customer/note），5类工单（编号用途互换、独立去重、金额、存在性关联），明细有空值、负数和一对多。每轮及阶段单独列分母；4次重跑轮换方法顺序，报告中位数，不累计历史样本。','',
'## 最大规模：9000物理表/288000行','',
'| 阶段 | 每组请求 | 允许执行 | 拒绝/过期 | 构造+产物范围检查中位批次毫秒（重构/独立片段/骨架/模板） | 门禁+构造+实际SQL执行取回中位批次毫秒（同顺序） |','|---|---:|---:|---:|---|---|']
for p,label in zip(phases,labels):
    z=b['fresh'][0][p];cnt=z['counts']; build='/'.join(f'{med(b[m],p,"construction_ms"):.2f}' for m in modes);pipe='/'.join(f'{med(b[m],p,"measured_pipeline_ms"):.2f}' for m in modes)
    lines.append(f"|{label}|{z['requests']}|{cnt.get('OK',0)}|{cnt.get('DENIED',0)+cnt.get('STALE',0)}|{build}|{pipe}|")
lines.extend(['',f'热复用后的缓存对象估计（递归 Python getsizeof，非进程 RSS、非数据库内存；包括缓存容器）：'+ '；'.join(f'{n} {b[m][0]["hot"]["cache_bytes"]/1024:.2f} KiB' for n,m in zip(names,modes))+'。',
'模板更新后1%领域逐出150份模板，30%逐出4500份；直接按领域分区清理，而非扫描完整缓存。局部更新的实际资源取决于准确的影响范围。所有规模、各重复、各阶段的候选状态和完整结果均与Python oracle一致，零已观察不一致。结果不代表真实企业SQL正确率。','',
'## 构造与失效开销单独扫描（无SQL执行）','',
'每个影响比例独立从已暖缓存开始，15000个构造/验签，4次轮换；“受影响领域”触发结构规则改变，包含缓存清理及重新构造，未计预热成本。此扫描只使用与9000表实验对应的表标识，不另建物理表。','',
'| 影响领域 | 重构 ms | 独立片段 ms | 逻辑骨架 ms | 物理模板 ms |','|---:|---:|---:|---:|---:|'])
for rate,v in sw['results'].items():lines.append('|'+rate+'%|'+'|'.join(f'{v[m]["median_total_ms"]:.2f}' for m in modes)+'|')
f=e['fault_injection'];q=pc['prechecked_then_revoked'];n=pc['same_template_different_current_grants']
lines+=['','## 反例与权限（独立分母）',f"- 旧规则/版本产物：{f['stale']['attempts']} 次全部拒绝；若不核验直接用旧SQL复放，{f['stale']['wrong_if_executed']} 次返回不同数值/分组（其余相同也不构成当前授权的证据）。",
f"- 分组/去重字段用途交换：{f['swapped_roles']['attempts']} 次全部拒绝错误签名；若直接执行旧组合，{f['swapped_roles']['wrong_if_executed']} 次结果不一致。",
f"- 独立权限控制：{q['prepared']} 次实际预检获准后撤权，全部在SQL前阻断；若忽略撤权执行旧SQL，{q['unsafe_would_return_rows']} 次返回数据。",
f"- 同一物理模板切换当前身份：{n['requests']} 次正确使用当次权限参数；若复用原宽权限参数，{n['wrong_with_reused_wider_params']} 次结果不一致。",
'','## 局限','- 本实验只验证有明确符号定义的5类查询。未测任意自然语言→SQL、模板发现、SQL AST等价性、LLM生成延迟、真实数据库网络与索引优化、真实权限系统或维护人员工时。','- 计时是单次机器上的CPU/Python与SQLite观察；独立片段的函数调用、字典操作和构造路径固定，换实现会改变收益。主实验内部SQLite语句缓存关闭，保留其他数据库运行时开销。构造阶段包含可信产物签名核对；pipeline仅计门禁、构造及实际执行取回，不含oracle或环境启动。','- 扫描中的百分比不是通用阈值。应根据复用率、受影响范围、缓存大小、失效/验证成本动态决定。','- 只有受信编译产物在版本与结构合同都匹配时才可复用，不能拿相似文本/旧结果代替证据；角色切换时必须重新验权并绑定当前参数。','','## 复现','```bash','python benchmark.py --domains 100 1000 3000','python construction_sweep.py','python permission_control.py','python make_report.py','```','']
Path('README.md').write_text('\n'.join(lines))
